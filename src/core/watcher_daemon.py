"""Real-time debounced filesystem watcher and scheduled backup daemon."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from src.core.retention_manager import RetentionManager
from src.core.snapshot_engine import SnapshotEngine, _is_subpath
from src.models.backup_models import BackupJob, DaemonEvent, DaemonState, SnapshotManifest
from src.utils.pattern_matcher import normalize_rel_path, should_exclude


class _JobWatchHandler(FileSystemEventHandler):
    """Watchdog event handler that filters exclusions and resets a job's debounce timer."""

    def __init__(
        self,
        job: BackupJob,
        on_relevant_change: Callable[[BackupJob, str], None],
    ) -> None:
        super().__init__()
        self._job = job
        self._source_root = Path(job.source_dir).resolve()
        self._vault_root = Path(job.vault_dir).resolve()
        self._vault_inside_source = _is_subpath(self._vault_root, self._source_root)
        self._on_relevant_change = on_relevant_change

    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        src_path = getattr(event, "src_path", None)
        dest_path = getattr(event, "dest_path", None)

        for candidate in (src_path, dest_path):
            if not candidate:
                continue
            if self._is_watched_file(str(candidate)):
                self._on_relevant_change(self._job, str(candidate))
                return

    def _is_watched_file(self, raw_path: str) -> bool:
        try:
            target = Path(raw_path).resolve()
        except OSError:
            return False

        if self._vault_inside_source and _is_subpath(target, self._vault_root):
            return False

        try:
            rel = normalize_rel_path(str(target.relative_to(self._source_root)))
        except ValueError:
            return False

        if not rel:
            return False

        return not should_exclude(rel, self._job.exclude_patterns)


class DebouncedBackupDaemon:
    """Coordinates watchdog observers, per-job debounce timers, and scheduled snapshots."""

    def __init__(
        self,
        snapshot_engine: Optional[SnapshotEngine] = None,
        retention_manager: Optional[RetentionManager] = None,
        on_event: Optional[Callable[[DaemonEvent], None]] = None,
        on_snapshot_created: Optional[Callable[[BackupJob, SnapshotManifest], None]] = None,
    ) -> None:
        self._snapshot_engine = snapshot_engine or SnapshotEngine()
        self._retention_manager = retention_manager or RetentionManager(self._snapshot_engine)
        self._on_event = on_event
        self._on_snapshot_created = on_snapshot_created

        self._state: DaemonState = DaemonState.STOPPED
        self._control_lock = threading.RLock()
        self._job_locks: dict[str, threading.Lock] = {}
        self._debounce_timers: dict[str, threading.Timer] = {}
        self._jobs: dict[str, BackupJob] = {}
        self._last_scheduled_run: dict[str, float] = {}

        self._observer: Optional[Observer] = None
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: Optional[threading.Thread] = None

    @property
    def state(self) -> DaemonState:
        with self._control_lock:
            return self._state

    def start(self, jobs: list[BackupJob]) -> None:
        """Start watching all enabled jobs and launch the periodic scheduler thread."""
        with self._control_lock:
            self._stop_internal()
            self._jobs = {job.job_id: job for job in jobs}
            now = time.monotonic()
            self._last_scheduled_run = {job.job_id: now for job in jobs}

            observer = Observer()
            watched_count = 0
            for job in jobs:
                if not job.enabled:
                    continue
                source_path = Path(job.source_dir)
                if not source_path.exists() or not source_path.is_dir():
                    self._emit(
                        "WARN",
                        job.name,
                        f"Skipped watching missing source directory: {job.source_dir}",
                    )
                    continue
                handler = _JobWatchHandler(job, self._schedule_debounced_snapshot)
                observer.schedule(handler, str(source_path.resolve()), recursive=True)
                watched_count += 1

            observer.daemon = True
            observer.start()
            self._observer = observer
            self._state = DaemonState.RUNNING

            self._scheduler_stop.clear()
            self._scheduler_thread = threading.Thread(
                target=self._scheduler_loop,
                name="BackupDaemonScheduler",
                daemon=True,
            )
            self._scheduler_thread.start()

            self._emit(
                "INFO",
                "Daemon",
                f"Watcher daemon started ({watched_count} active watched job(s)).",
            )

    def reload_jobs(self, jobs: list[BackupJob]) -> None:
        """Hot-reload watched jobs while preserving PAUSED state if currently paused."""
        with self._control_lock:
            was_paused = self._state == DaemonState.PAUSED
            self.start(jobs)
            if was_paused:
                self._state = DaemonState.PAUSED
                self._cancel_all_timers()
                self._emit("INFO", "Daemon", "Reloaded jobs while remaining paused.")

    def pause(self) -> None:
        """Pause automatic watcher and scheduled snapshots (manual backups still allowed)."""
        with self._control_lock:
            if self._state != DaemonState.RUNNING:
                return
            self._state = DaemonState.PAUSED
            self._cancel_all_timers()
            self._emit("WARN", "Daemon", "Background watcher daemon paused.")

    def resume(self) -> None:
        """Resume automatic watcher and scheduled snapshots."""
        with self._control_lock:
            if self._state != DaemonState.PAUSED:
                return
            self._state = DaemonState.RUNNING
            self._emit("SUCCESS", "Daemon", "Background watcher daemon resumed.")

    def stop(self) -> None:
        """Stop all observers, cancel pending debounce timers, and terminate scheduler."""
        with self._control_lock:
            if self._state == DaemonState.STOPPED:
                return
            self._stop_internal()
            self._emit("INFO", "Daemon", "Watcher daemon stopped.")

    def trigger_manual_backup(
        self,
        job: BackupJob,
        skip_if_unchanged: bool = False,
    ) -> Optional[SnapshotManifest]:
        """Run an immediate manual backup + retention enforcement under the job lock."""
        return self._run_job_backup(
            job,
            trigger="MANUAL",
            skip_if_unchanged=skip_if_unchanged,
        )

    def _stop_internal(self) -> None:
        self._cancel_all_timers()
        self._scheduler_stop.set()
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=3.0)
            except Exception:
                pass
            self._observer = None
        if self._scheduler_thread is not None and self._scheduler_thread.is_alive():
            self._scheduler_thread.join(timeout=2.0)
        self._scheduler_thread = None
        self._state = DaemonState.STOPPED

    def _cancel_all_timers(self) -> None:
        for timer in self._debounce_timers.values():
            timer.cancel()
        self._debounce_timers.clear()

    def _get_job_lock(self, job_id: str) -> threading.Lock:
        with self._control_lock:
            lock = self._job_locks.get(job_id)
            if lock is None:
                lock = threading.Lock()
                self._job_locks[job_id] = lock
            return lock

    def _schedule_debounced_snapshot(self, job: BackupJob, changed_path: str) -> None:
        with self._control_lock:
            if self._state != DaemonState.RUNNING or not job.enabled:
                return

            existing = self._debounce_timers.get(job.job_id)
            if existing is not None:
                existing.cancel()

            delay = max(0.2, float(job.debounce_seconds))
            timer = threading.Timer(
                delay,
                self._on_debounce_fired,
                args=(job.job_id,),
            )
            timer.daemon = True
            self._debounce_timers[job.job_id] = timer
            timer.start()

    def _on_debounce_fired(self, job_id: str) -> None:
        with self._control_lock:
            self._debounce_timers.pop(job_id, None)
            if self._state != DaemonState.RUNNING:
                return
            job = self._jobs.get(job_id)
            if job is None or not job.enabled:
                return

        self._run_job_backup(job, trigger="WATCHER", skip_if_unchanged=True)

    def _scheduler_loop(self) -> None:
        while not self._scheduler_stop.wait(timeout=1.0):
            with self._control_lock:
                if self._state != DaemonState.RUNNING:
                    continue
                due_jobs: list[BackupJob] = []
                now = time.monotonic()
                for job in self._jobs.values():
                    if not job.enabled or job.interval_minutes <= 0:
                        continue
                    last_run = self._last_scheduled_run.get(job.job_id, now)
                    if (now - last_run) >= (job.interval_minutes * 60.0):
                        self._last_scheduled_run[job.job_id] = now
                        due_jobs.append(job)

            for job in due_jobs:
                self._run_job_backup(job, trigger="SCHEDULED", skip_if_unchanged=True)

    def _run_job_backup(
        self,
        job: BackupJob,
        trigger: str,
        skip_if_unchanged: bool,
    ) -> Optional[SnapshotManifest]:
        lock = self._get_job_lock(job.job_id)
        with lock:
            try:
                manifest = self._snapshot_engine.create_snapshot(
                    job,
                    trigger=trigger,
                    skip_if_unchanged=skip_if_unchanged,
                )
                if manifest is None:
                    self._emit(
                        "INFO",
                        job.name,
                        f"[{trigger}] No file content changes detected; skipped redundant snapshot.",
                    )
                    return None

                self._emit(
                    "SUCCESS",
                    job.name,
                    (
                        f"[{trigger}] Created {manifest.snapshot_id} "
                        f"({manifest.total_files} files: {manifest.changed_files} new/mod, "
                        f"{manifest.deduplicated_files} deduped)."
                    ),
                )

                pruned, reclaimed_blobs, reclaimed_bytes = (
                    self._retention_manager.enforce_retention(job)
                )
                if pruned > 0 or reclaimed_blobs > 0:
                    self._emit(
                        "INFO",
                        job.name,
                        (
                            f"Retention GC pruned {pruned} snapshot(s) and reclaimed "
                            f"{reclaimed_blobs} blob(s) ({reclaimed_bytes:,} bytes)."
                        ),
                    )

                if self._on_snapshot_created is not None:
                    try:
                        self._on_snapshot_created(job, manifest)
                    except Exception:
                        pass

                return manifest
            except Exception as exc:
                self._emit("ERROR", job.name, f"[{trigger}] Backup failed: {exc}")
                return None

    def _emit(self, level: str, job_name: str, message: str) -> None:
        if self._on_event is None:
            return
        event = DaemonEvent(
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            level=level,
            job_name=job_name,
            message=message,
        )
        try:
            self._on_event(event)
        except Exception:
            pass
