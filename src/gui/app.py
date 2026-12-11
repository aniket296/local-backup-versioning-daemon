"""Full Native Windows Backup Vault Studio & System Tray Daemon application."""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from PIL import Image

from src.core.integrity_verifier import IntegrityVerifier
from src.core.restore_engine import RestoreEngine
from src.core.retention_manager import RetentionManager
from src.core.snapshot_engine import SnapshotEngine
from src.core.watcher_daemon import DebouncedBackupDaemon
from src.gui.components.job_list import JobConfigWizard, JobListPanel
from src.gui.components.kpi_strip import KpiStrip
from src.gui.components.snapshot_explorer import SnapshotExplorer
from src.gui.components.toolbar import StudioToolbar
from src.gui.styles import COLORS, apply_vault_theme, resolve_asset_path
from src.models.backup_models import (
    BackupJob,
    CompressionMode,
    DaemonEvent,
    DaemonState,
    IntegrityReport,
    SnapshotManifest,
)
from src.utils.config import (
    get_app_state_dir,
    load_app_settings,
    load_jobs,
    save_jobs,
)
from src.utils.logger import setup_logger


class BackupVaultStudioApp:
    """High-DPI Windows Desktop Studio for Automated Local Backup & Versioning Daemon."""

    def __init__(
        self,
        root: tk.Tk,
        state_dir: Optional[Path] = None,
        enable_tray: bool = True,
    ) -> None:
        self.root = root
        self.state_dir = state_dir
        self._enable_tray = enable_tray
        self.settings = load_app_settings()
        self.jobs: list[BackupJob] = load_jobs(state_dir=self.state_dir)
        self._selected_job: Optional[BackupJob] = None
        self._integrity_reports: dict[str, IntegrityReport] = {}

        # Thread-safe queues for cross-thread UI updates
        self._event_queue: queue.Queue[DaemonEvent] = queue.Queue()
        self._ui_action_queue: queue.Queue[tuple[str, object]] = queue.Queue()

        self.logger = setup_logger(
            level=self.settings.log_level,
            state_dir=self.state_dir,
            event_queue=None,
        )

        # Core engines
        self.snapshot_engine = SnapshotEngine()
        self.retention_manager = RetentionManager(self.snapshot_engine)
        self.restore_engine = RestoreEngine()
        self.integrity_verifier = IntegrityVerifier()
        self.daemon = DebouncedBackupDaemon(
            snapshot_engine=self.snapshot_engine,
            retention_manager=self.retention_manager,
            on_event=self._enqueue_daemon_event,
            on_snapshot_created=self._on_background_snapshot_created,
        )

        self._tray_icon = None
        self._tray_thread: Optional[threading.Thread] = None
        self._poll_after_id: Optional[str] = None
        self._shutting_down = False

        # Configure window
        self.root.title("Automated Local Backup & Versioning Daemon")
        self.root.geometry("1320x800")
        self.root.minsize(1060, 680)

        apply_vault_theme(self.root)
        self._apply_window_icon()

        # Assemble studio layout
        self.toolbar = StudioToolbar(
            self.root,
            on_add_job=self._handle_add_job,
            on_backup_now=self._handle_backup_now,
            on_seed_demo=self._handle_seed_demo,
            on_toggle_daemon=self._handle_toggle_daemon,
            on_verify_integrity=self._handle_verify_integrity,
            on_minimize_tray=self._handle_minimize_tray,
        )
        self.toolbar.pack(fill=tk.X, side=tk.TOP)

        self.kpi_strip = KpiStrip(self.root)
        self.kpi_strip.pack(fill=tk.X, side=tk.TOP)

        self.workspace_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        self.workspace_pane.pack(fill=tk.BOTH, expand=True, padx=14, pady=(4, 8))

        self.job_list = JobListPanel(
            self.workspace_pane,
            on_select_job=self._on_job_selected,
            on_edit_job=self._handle_edit_job,
            on_remove_job=self._handle_remove_job,
            on_open_vault=self._handle_open_vault,
        )
        self.snapshot_explorer = SnapshotExplorer(
            self.workspace_pane,
            on_restore_full=self._handle_restore_full,
            on_restore_file=self._handle_restore_file,
            on_compute_diff=self._handle_compute_diff,
        )

        self.workspace_pane.add(self.job_list, weight=1)
        self.workspace_pane.add(self.snapshot_explorer, weight=4)

        self.status_var = tk.StringVar(value="Vault Studio initialized.")
        status_bar = ttk.Frame(self.root, style="StatusBar.TFrame", padding=(14, 6))
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Frame(status_bar, height=1, bg=COLORS["border"]).place(
            relx=0, rely=0, relwidth=1.0, anchor=tk.NW
        )
        ttk.Label(status_bar, textvariable=self.status_var, style="Muted.TLabel").pack(
            side=tk.LEFT
        )
        ttk.Label(
            status_bar,
            text="100% Offline Local Vault  •  SHA-256 Deduplicated",
            style="Muted.TLabel",
        ).pack(side=tk.RIGHT)

        # Window close protocol (minimize to tray if enabled)
        self.root.protocol("WM_DELETE_WINDOW", self._on_window_close)

        # Load jobs, start daemon & tray, start UI queue poller
        self.job_list.set_jobs(self.jobs)
        self.daemon.start(self.jobs)
        self._refresh_kpis()
        self._start_tray_icon()
        self._schedule_queue_poll()

    # ------------------------------------------------------------------
    # Thread-Safe Event & UI Queue Polling
    # ------------------------------------------------------------------
    def _enqueue_daemon_event(self, event: DaemonEvent) -> None:
        self._event_queue.put(event)
        log_method = {
            "INFO": self.logger.info,
            "SUCCESS": self.logger.info,
            "WARN": self.logger.warning,
            "ERROR": self.logger.error,
        }.get(event.level.upper(), self.logger.info)
        log_method("[%s] %s", event.job_name, event.message)

    def _on_background_snapshot_created(
        self, job: BackupJob, manifest: SnapshotManifest
    ) -> None:
        self._ui_action_queue.put(("snapshot_created", (job.job_id, manifest.created_at)))

    def _schedule_queue_poll(self) -> None:
        if self._shutting_down:
            return
        self._drain_queues()
        self._poll_after_id = self.root.after(250, self._schedule_queue_poll)

    def _drain_queues(self) -> None:
        while True:
            try:
                event = self._event_queue.get_nowait()
            except queue.Empty:
                break
            self.snapshot_explorer.append_event(event)
            self.status_var.set(f"[{event.job_name}] {event.message}")

        needs_refresh = False
        while True:
            try:
                action, payload = self._ui_action_queue.get_nowait()
            except queue.Empty:
                break

            if action == "snapshot_created":
                job_id, created_at = payload  # type: ignore[misc]
                for job in self.jobs:
                    if job.job_id == job_id:
                        job.last_snapshot_at = created_at
                save_jobs(self.jobs, state_dir=self.state_dir)
                needs_refresh = True
            elif action == "integrity_done":
                job_id, report = payload  # type: ignore[misc]
                self._handle_integrity_result(job_id, report)
            elif action == "show_window":
                self._restore_from_tray()
            elif action == "toggle_daemon":
                self._handle_toggle_daemon()
            elif action == "backup_all":
                self._backup_all_jobs_async()
            elif action == "exit_app":
                self.shutdown()
                return

        if needs_refresh:
            selected_id = self._selected_job.job_id if self._selected_job else None
            self.job_list.set_jobs(self.jobs, select_job_id=selected_id)
            self._refresh_selected_job_view()

    # ------------------------------------------------------------------
    # Job Selection & Refresh
    # ------------------------------------------------------------------
    def _on_job_selected(self, job: Optional[BackupJob]) -> None:
        self._selected_job = job
        self._refresh_selected_job_view()

    def _refresh_selected_job_view(self) -> None:
        if self._selected_job is None:
            self.snapshot_explorer.set_snapshots(None, [])
        else:
            snaps = self.snapshot_engine.list_snapshots(self._selected_job.vault_dir)
            self.snapshot_explorer.set_snapshots(self._selected_job.name, snaps)
        self._refresh_kpis()

    def _refresh_kpis(self) -> None:
        active_jobs = sum(1 for j in self.jobs if j.enabled)

        if self._selected_job is not None:
            stats = self.snapshot_engine.get_vault_stats(self._selected_job.vault_dir)
            total_snaps = int(stats["total_snapshots"])
            space_saved_pct = float(stats["space_saved_pct"])
            physical_bytes = int(stats["physical_bytes"])
            scope = f"Vault: {self._selected_job.name}"
            report = self._integrity_reports.get(self._selected_job.job_id)
        else:
            total_snaps = 0
            physical_bytes = 0
            logical_bytes = 0
            for job in self.jobs:
                st = self.snapshot_engine.get_vault_stats(job.vault_dir)
                total_snaps += int(st["total_snapshots"])
                physical_bytes += int(st["physical_bytes"])
                logical_bytes += int(st["logical_bytes"])
            space_saved_pct = (
                round((max(0, logical_bytes - physical_bytes) / logical_bytes) * 100.0, 1)
                if logical_bytes > 0
                else 0.0
            )
            scope = "Across all vaults"
            report = None

        if report is None:
            integrity_status = "UNCHECKED"
            integrity_detail = "Click Verify Vault Integrity"
        elif report.passed:
            integrity_status = "VERIFIED"
            integrity_detail = (
                f"{report.blobs_verified} blob(s) across {report.snapshots_checked} snap(s)"
            )
        else:
            integrity_status = "ISSUES"
            integrity_detail = f"{len(report.issues)} integrity issue(s) detected"

        self.kpi_strip.update_metrics(
            active_jobs=active_jobs,
            total_jobs=len(self.jobs),
            total_snapshots=total_snaps,
            space_saved_pct=space_saved_pct,
            physical_bytes=physical_bytes,
            daemon_state=self.daemon.state,
            integrity_status=integrity_status,
            integrity_detail=integrity_detail,
            snapshot_scope=scope,
        )

    # ------------------------------------------------------------------
    # Toolbar & Sidebar Actions
    # ------------------------------------------------------------------
    def _handle_add_job(self) -> None:
        wizard = JobConfigWizard(self.root, self.settings)
        self.root.wait_window(wizard)
        if wizard.result is None:
            return

        new_job = wizard.result
        self.jobs.append(new_job)
        save_jobs(self.jobs, state_dir=self.state_dir)
        self.daemon.reload_jobs(self.jobs)
        self.job_list.set_jobs(self.jobs, select_job_id=new_job.job_id)
        self._selected_job = new_job
        self._refresh_selected_job_view()
        self._post_local_event("SUCCESS", new_job.name, f"Added watch job for {new_job.source_dir}")

    def _handle_edit_job(self, job: BackupJob) -> None:
        wizard = JobConfigWizard(self.root, self.settings, existing_job=job)
        self.root.wait_window(wizard)
        if wizard.result is None:
            return

        updated = wizard.result
        for idx, existing in enumerate(self.jobs):
            if existing.job_id == updated.job_id:
                self.jobs[idx] = updated
                break

        save_jobs(self.jobs, state_dir=self.state_dir)
        self.daemon.reload_jobs(self.jobs)
        self.job_list.set_jobs(self.jobs, select_job_id=updated.job_id)
        self._selected_job = updated
        self._refresh_selected_job_view()
        self._post_local_event("INFO", updated.name, "Updated watch job configuration.")

    def _handle_remove_job(self, job: BackupJob) -> None:
        confirmed = messagebox.askyesno(
            "Remove Watch Job",
            (
                f"Remove '{job.name}' from the watched job list?\n\n"
                "Your existing backup vault files on disk will NOT be deleted."
            ),
            parent=self.root,
        )
        if not confirmed:
            return

        self.jobs = [j for j in self.jobs if j.job_id != job.job_id]
        self._integrity_reports.pop(job.job_id, None)
        save_jobs(self.jobs, state_dir=self.state_dir)
        self.daemon.reload_jobs(self.jobs)
        self.job_list.set_jobs(self.jobs)
        self._refresh_selected_job_view()
        self._post_local_event("WARN", job.name, "Removed watch job from active registry.")

    def _handle_open_vault(self, job: BackupJob) -> None:
        vault_path = Path(job.vault_dir)
        vault_path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(vault_path))  # type: ignore[attr-defined]
        self.status_var.set(f"Opened vault folder: {vault_path}")

    def _handle_backup_now(self) -> None:
        if self._selected_job is not None:
            target_job = self._selected_job
            self.status_var.set(f"Running manual snapshot for '{target_job.name}'...")
            threading.Thread(
                target=self.daemon.trigger_manual_backup,
                args=(target_job, False),
                daemon=True,
            ).start()
        elif self.jobs:
            self._backup_all_jobs_async()
        else:
            messagebox.showinfo(
                "No Watch Jobs",
                "Add a watch job or click 'Seed Demo Workspace' to create your first snapshot.",
                parent=self.root,
            )

    def _backup_all_jobs_async(self) -> None:
        jobs_snapshot = list(self.jobs)

        def _worker() -> None:
            for job in jobs_snapshot:
                if job.enabled:
                    self.daemon.trigger_manual_backup(job, skip_if_unchanged=False)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_toggle_daemon(self) -> None:
        if self.daemon.state == DaemonState.PAUSED:
            self.daemon.resume()
            self.toolbar.set_daemon_paused(False)
        elif self.daemon.state == DaemonState.RUNNING:
            self.daemon.pause()
            self.toolbar.set_daemon_paused(True)
        else:
            self.daemon.start(self.jobs)
            self.toolbar.set_daemon_paused(False)
        self._refresh_kpis()

    def _handle_verify_integrity(self) -> None:
        if self._selected_job is None:
            messagebox.showinfo(
                "Select a Job",
                "Please select a watched directory job to run a SHA-256 vault integrity scrub.",
                parent=self.root,
            )
            return

        job = self._selected_job
        self.status_var.set(f"Scrubbing SHA-256 blobs for '{job.name}'...")
        self._post_local_event("INFO", job.name, "Started cryptographic SHA-256 vault scrub...")

        def _scrub_worker() -> None:
            report = self.integrity_verifier.verify_vault(job)
            self._ui_action_queue.put(("integrity_done", (job.job_id, report)))

        threading.Thread(target=_scrub_worker, daemon=True).start()

    def _handle_integrity_result(self, job_id: str, report: IntegrityReport) -> None:
        self._integrity_reports[job_id] = report
        job = next((j for j in self.jobs if j.job_id == job_id), None)
        job_name = job.name if job else job_id

        if report.passed:
            self._post_local_event(
                "SUCCESS",
                job_name,
                (
                    f"Integrity scrub PASSED: verified {report.blobs_verified} unique blob(s) "
                    f"across {report.snapshots_checked} snapshot(s)."
                ),
            )
        else:
            self._post_local_event(
                "ERROR",
                job_name,
                f"Integrity scrub FAILED with {len(report.issues)} issue(s)!",
            )
            for issue in report.issues:
                self._post_local_event(
                    "ERROR",
                    job_name,
                    f"[{issue.issue_type}] {issue.snapshot_id} :: {issue.relative_path} — {issue.details}",
                )
            self.snapshot_explorer.select_audit_log_tab()

        self._refresh_kpis()

    # ------------------------------------------------------------------
    # Granular Restore & Unified Text Diff Handlers
    # ------------------------------------------------------------------
    def _handle_restore_full(self, manifest: SnapshotManifest) -> None:
        if self._selected_job is None:
            return
        dest_dir = filedialog.askdirectory(
            title=f"Select Destination Folder to Restore {manifest.snapshot_id}",
            parent=self.root,
        )
        if not dest_dir:
            return
        try:
            count = self.restore_engine.restore_full_snapshot(
                self._selected_job.vault_dir, manifest, dest_dir
            )
            self._post_local_event(
                "SUCCESS",
                self._selected_job.name,
                f"Restored {count} file(s) from {manifest.snapshot_id} -> {dest_dir}",
            )
            messagebox.showinfo(
                "Snapshot Restored",
                f"Successfully restored {count} file(s) from {manifest.snapshot_id} to:\n{dest_dir}",
                parent=self.root,
            )
        except Exception as exc:
            self._post_local_event("ERROR", self._selected_job.name, f"Full restore failed: {exc}")
            messagebox.showerror("Restore Failed", str(exc), parent=self.root)

    def _handle_restore_file(self, manifest: SnapshotManifest, relative_path: str) -> None:
        if self._selected_job is None:
            return

        original_target = Path(self._selected_job.source_dir) / relative_path
        choice = messagebox.askyesnocancel(
            "Restore File",
            (
                f"Restore '{relative_path}' from {manifest.snapshot_id}?\n\n"
                f"• Yes: Restore directly to original location:\n  {original_target}\n"
                "• No: Choose a custom recovery file path\n"
                "• Cancel: Abort restore"
            ),
            parent=self.root,
        )
        if choice is None:
            return

        if choice:
            dest_path = str(original_target)
        else:
            dest_path = filedialog.asksaveasfilename(
                title=f"Save Restored File ({Path(relative_path).name})",
                initialfile=Path(relative_path).name,
                parent=self.root,
            )
            if not dest_path:
                return

        try:
            restored = self.restore_engine.restore_single_file(
                self._selected_job.vault_dir, manifest, relative_path, dest_path
            )
            self._post_local_event(
                "SUCCESS",
                self._selected_job.name,
                f"Restored '{relative_path}' ({manifest.snapshot_id}) -> {restored}",
            )
            messagebox.showinfo(
                "File Restored",
                f"Restored '{relative_path}' to:\n{restored}",
                parent=self.root,
            )
        except Exception as exc:
            self._post_local_event("ERROR", self._selected_job.name, f"File restore failed: {exc}")
            messagebox.showerror("Restore Failed", str(exc), parent=self.root)

    def _handle_compute_diff(
        self,
        older: SnapshotManifest,
        newer: SnapshotManifest,
        relative_path: str,
    ) -> str:
        if self._selected_job is None:
            return "No active job selected."
        try:
            return self.restore_engine.diff_file_versions(
                self._selected_job.vault_dir, older, newer, relative_path
            )
        except Exception as exc:
            return f"Error computing diff: {exc}"

    # ------------------------------------------------------------------
    # Demo Workspace Seeding
    # ------------------------------------------------------------------
    def seed_demo_workspace(self) -> BackupJob:
        """Create a pre-populated demo workspace & vault with 2 differential snapshots."""
        base_dir = get_app_state_dir(self.state_dir) / "demo_workspace"
        source_dir = base_dir / "project_src"
        vault_dir = base_dir / "backup_vault"
        source_dir.mkdir(parents=True, exist_ok=True)
        vault_dir.mkdir(parents=True, exist_ok=True)

        demo_job_id = "job_demo_workspace"
        existing = next((j for j in self.jobs if j.job_id == demo_job_id), None)
        if existing is None:
            demo_job = BackupJob(
                job_id=demo_job_id,
                name="Demo Project Workspace",
                source_dir=str(source_dir),
                vault_dir=str(vault_dir),
                debounce_seconds=3,
                max_snapshots=15,
                max_vault_mb=512,
                compression=CompressionMode.ZLIB,
                enabled=True,
            )
            self.jobs.insert(0, demo_job)
        else:
            demo_job = existing

        # Snapshot 1: Initial version + file that will be accidentally deleted before Snapshot 2
        (source_dir / "app_config.py").write_text(
            '"""Application configuration module."""\n\n'
            "APP_NAME = 'VaultDemo'\n"
            "MAX_RETRIES = 3\n"
            "TIMEOUT_SECONDS = 15\n"
            "COMPRESSION = 'zlib'\n",
            encoding="utf-8",
        )
        (source_dir / "architecture_notes.md").write_text(
            "# Architecture Notes\n\n"
            "- Content-addressed SHA-256 blob storage\n"
            "- Lossless zlib compression\n"
            "- Rolling snapshot retention\n",
            encoding="utf-8",
        )
        (source_dir / "deleted_research_draft.md").write_text(
            "# Research Draft (Deleted in Snapshot 2)\n\n"
            "This file existed in Snapshot 1 and was accidentally deleted before Snapshot 2.\n"
            "Use Point-in-Time File Browser -> Restore Selected File to recover it!\n",
            encoding="utf-8",
        )
        snap1 = self.snapshot_engine.create_snapshot(demo_job, trigger="MANUAL")

        # Snapshot 2: Modified code & notes + deleted draft file
        (source_dir / "app_config.py").write_text(
            '"""Application configuration module (v2)."""\n\n'
            "APP_NAME = 'VaultDemo'\n"
            "MAX_RETRIES = 5\n"
            "TIMEOUT_SECONDS = 30\n"
            "COMPRESSION = 'lzma'\n"
            "ENABLE_INTEGRITY_SCRUB = True\n",
            encoding="utf-8",
        )
        (source_dir / "architecture_notes.md").write_text(
            "# Architecture Notes\n\n"
            "- Content-addressed SHA-256 blob storage\n"
            "- Lossless zlib and lzma compression\n"
            "- Rolling snapshot retention with mark-and-sweep GC\n"
            "- Real-time debounced watchdog daemon\n",
            encoding="utf-8",
        )
        deleted_file = source_dir / "deleted_research_draft.md"
        if deleted_file.exists():
            deleted_file.unlink()
        snap2 = self.snapshot_engine.create_snapshot(demo_job, trigger="WATCHER")

        save_jobs(self.jobs, state_dir=self.state_dir)
        self.daemon.reload_jobs(self.jobs)
        self.job_list.set_jobs(self.jobs, select_job_id=demo_job.job_id)
        self._selected_job = demo_job
        self._refresh_selected_job_view()

        s1_id = snap1.snapshot_id if snap1 else "v1"
        s2_id = snap2.snapshot_id if snap2 else "v2"
        self._post_local_event(
            "SUCCESS",
            demo_job.name,
            f"Seeded demo workspace with 2 differential snapshots ({s1_id}, {s2_id}).",
        )
        return demo_job

    def _handle_seed_demo(self) -> None:
        try:
            self.seed_demo_workspace()
            self.status_var.set("Demo workspace seeded with 2 differential snapshots.")
        except Exception as exc:
            self._post_local_event("ERROR", "Demo", f"Failed to seed demo workspace: {exc}")
            messagebox.showerror("Seed Demo Failed", str(exc), parent=self.root)

    # ------------------------------------------------------------------
    # Windows System Tray (pystray) & Lifecycle
    # ------------------------------------------------------------------
    def _start_tray_icon(self) -> None:
        if not self._enable_tray:
            return
        try:
            import pystray

            icon_path = resolve_asset_path("assets/app_icon.ico")
            if icon_path.exists():
                tray_image = Image.open(icon_path)
            else:
                tray_image = Image.new("RGBA", (64, 64), (212, 168, 83, 255))

            menu = pystray.Menu(
                pystray.MenuItem(
                    "Open Studio",
                    lambda _icon, _item: self._ui_action_queue.put(("show_window", None)),
                    default=True,
                ),
                pystray.MenuItem(
                    "Backup All Now",
                    lambda _icon, _item: self._ui_action_queue.put(("backup_all", None)),
                ),
                pystray.MenuItem(
                    "Pause/Resume Daemon",
                    lambda _icon, _item: self._ui_action_queue.put(("toggle_daemon", None)),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "Exit",
                    lambda _icon, _item: self._ui_action_queue.put(("exit_app", None)),
                ),
            )
            self._tray_icon = pystray.Icon(
                "LocalBackupDaemon",
                tray_image,
                "Automated Local Backup & Versioning Daemon",
                menu,
            )
            self._tray_thread = threading.Thread(
                target=self._tray_icon.run,
                name="SystemTrayThread",
                daemon=True,
            )
            self._tray_thread.start()
        except Exception:
            self._tray_icon = None

    def _handle_minimize_tray(self) -> None:
        if self._tray_icon is not None:
            self.root.withdraw()
            self.status_var.set("Running in Windows system tray.")
        else:
            self.root.iconify()

    def _restore_from_tray(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _on_window_close(self) -> None:
        if self.settings.minimize_to_tray and self._tray_icon is not None:
            self._handle_minimize_tray()
        else:
            self.shutdown()

    def shutdown(self) -> None:
        """Cleanly stop the watcher daemon, tray icon, polling timer, and Tk root."""
        if self._shutting_down:
            return
        self._shutting_down = True

        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except tk.TclError:
                pass
            self._poll_after_id = None

        try:
            self.daemon.stop()
        except Exception:
            pass

        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
            self._tray_icon = None

        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _apply_window_icon(self) -> None:
        icon_path = resolve_asset_path("assets/app_icon.ico")
        if icon_path.exists():
            try:
                self.root.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass

    def _post_local_event(self, level: str, job_name: str, message: str) -> None:
        self._enqueue_daemon_event(
            DaemonEvent(
                timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                level=level,
                job_name=job_name,
                message=message,
            )
        )
