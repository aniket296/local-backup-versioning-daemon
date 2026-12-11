"""Unit tests for exclusion pattern matching and the debounced watchdog backup daemon."""

from __future__ import annotations

import time
from pathlib import Path

from src.core.snapshot_engine import SnapshotEngine
from src.core.watcher_daemon import DebouncedBackupDaemon
from src.models.backup_models import BackupJob, DaemonEvent, DaemonState
from src.utils.pattern_matcher import DEFAULT_EXCLUSION_PRESETS, should_exclude


def test_should_exclude_nested_folders_and_globs() -> None:
    dev_patterns = DEFAULT_EXCLUSION_PRESETS["Python / Node Dev"]

    assert should_exclude(".git/HEAD", dev_patterns)
    assert should_exclude("frontend\\node_modules\\react\\index.js", dev_patterns)
    assert should_exclude("src/__pycache__/main.cpython-314.pyc", dev_patterns)
    assert should_exclude("drafts/notes.tmp", dev_patterns)
    assert should_exclude("logs/service.log", dev_patterns)
    assert should_exclude("images/Thumbs.db", dev_patterns)
    assert should_exclude("build/output/app.bin", ["build/*"])

    assert not should_exclude("src/core/snapshot_engine.py", dev_patterns)
    assert not should_exclude("README.md", dev_patterns)
    assert not should_exclude("docs/design_spec.docx", dev_patterns)


def test_watcher_daemon_coalesces_burst_edits_and_ignores_excluded(
    tmp_path: Path,
    snapshot_engine: SnapshotEngine,
) -> None:
    source_dir = tmp_path / "live_src"
    vault_dir = tmp_path / "live_vault"
    source_dir.mkdir()
    vault_dir.mkdir()

    (source_dir / "chapter1.md").write_text("Draft 0", encoding="utf-8")

    job = BackupJob(
        job_id="watch-job",
        name="Live Watcher",
        source_dir=str(source_dir),
        vault_dir=str(vault_dir),
        debounce_seconds=1,
        max_snapshots=10,
    )

    events: list[DaemonEvent] = []
    daemon = DebouncedBackupDaemon(
        snapshot_engine=snapshot_engine,
        on_event=events.append,
    )

    daemon.start([job])
    assert daemon.state == DaemonState.RUNNING

    try:
        # Burst of rapid saves should coalesce into 1 debounced snapshot
        for idx in range(1, 5):
            (source_dir / "chapter1.md").write_text(f"Draft {idx}", encoding="utf-8")
            time.sleep(0.12)

        # Excluded .tmp file must NOT trigger a snapshot or be included
        (source_dir / "autosave.tmp").write_text("ignored temp", encoding="utf-8")

        # Wait past the 1s debounce window
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if len(snapshot_engine.list_snapshots(str(vault_dir))) >= 1:
                break
            time.sleep(0.15)

        # Wait an extra beat to make sure no duplicate burst snapshot fires
        time.sleep(1.3)

        snaps = snapshot_engine.list_snapshots(str(vault_dir))
        assert len(snaps) == 1
        assert snaps[0].trigger == "WATCHER"
        assert [f.relative_path for f in snaps[0].files] == ["chapter1.md"]

        # Pause daemon and verify edits do NOT trigger automatic snapshots while paused
        daemon.pause()
        assert daemon.state == DaemonState.PAUSED
        (source_dir / "chapter1.md").write_text("Draft while paused", encoding="utf-8")
        time.sleep(1.5)
        assert len(snapshot_engine.list_snapshots(str(vault_dir))) == 1

        # Resume daemon
        daemon.resume()
        assert daemon.state == DaemonState.RUNNING
    finally:
        daemon.stop()
        assert daemon.state == DaemonState.STOPPED
