"""Full-stack End-to-End (E2E) workflow tests booting BackupVaultStudioApp."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import pytest

from src.core.snapshot_engine import get_blobs_dir
from src.gui.app import BackupVaultStudioApp
from src.models.backup_models import BackupJob, CompressionMode, DaemonState
from src.utils.config import save_jobs


class _FakeTrayIcon:
    """Thread-safe mock for pystray.Icon that never blocks or spawns Win32 tray loops."""

    def __init__(self, name: str, icon: object, title: str, menu: object) -> None:
        self.name = name
        self.icon = icon
        self.title = title
        self.menu = menu
        self.running = False
        self.stopped = False

    def run(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False
        self.stopped = True


@pytest.fixture(scope="module")
def tk_master() -> Iterator[tk.Tk]:
    root = tk.Tk()
    root.withdraw()
    try:
        yield root
    finally:
        try:
            root.update_idletasks()
            root.destroy()
        except tk.TclError:
            pass


@pytest.fixture
def patched_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Isolate ~/.local_backup_daemon to tmp_path and mock pystray.Icon."""
    state_dir = tmp_path / ".local_backup_daemon"
    state_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    import pystray

    monkeypatch.setattr(pystray, "Icon", _FakeTrayIcon)
    return state_dir


def _wait_and_drain(
    app: BackupVaultStudioApp,
    predicate,
    timeout: float = 5.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app._drain_queues()
        app.root.update_idletasks()
        if predicate():
            return
        time.sleep(0.05)
    app._drain_queues()
    app.root.update_idletasks()
    assert predicate(), "Timed out waiting for async UI/daemon condition"


def test_e2e_app_boot_and_clean_shutdown(
    tk_master: tk.Tk,
    patched_env: Path,
) -> None:
    win = tk.Toplevel(tk_master)
    win.withdraw()
    app = BackupVaultStudioApp(win, state_dir=patched_env, enable_tray=True)
    try:
        win.update_idletasks()
        assert app.toolbar is not None
        assert app.kpi_strip is not None
        assert app.job_list is not None
        assert app.snapshot_explorer is not None
        assert app.daemon.state == DaemonState.RUNNING
        assert app._tray_icon is not None
        assert app._poll_after_id is not None
    finally:
        app.shutdown()

    assert app.daemon.state == DaemonState.STOPPED
    assert app._poll_after_id is None
    assert app._tray_icon is None
    # Confirm no dangling BackupDaemonScheduler thread remains alive
    alive_schedulers = [
        t for t in threading.enumerate() if t.name == "BackupDaemonScheduler" and t.is_alive()
    ]
    assert alive_schedulers == []


def test_e2e_seed_demo_workspace_and_version_diff(
    tk_master: tk.Tk,
    patched_env: Path,
) -> None:
    win = tk.Toplevel(tk_master)
    win.withdraw()
    app = BackupVaultStudioApp(win, state_dir=patched_env, enable_tray=True)
    try:
        app.toolbar.btn_seed_demo.invoke()
        app._drain_queues()
        win.update_idletasks()

        # Demo job appears in JobList
        selected = app.job_list.get_selected_job()
        assert selected is not None
        assert selected.job_id == "job_demo_workspace"

        # 2 differential snapshots appear in Snapshot Timeline
        timeline_ids = app.snapshot_explorer.timeline_tree.get_children()
        assert len(timeline_ids) == 2

        # File Browser populates
        assert len(app.snapshot_explorer.files_tree.get_children()) >= 2

        # Switch to Version Text Diff tab and verify +/- diff lines on app_config.py
        app.snapshot_explorer.notebook.select(2)
        app.snapshot_explorer.diff_file_var.set("app_config.py")
        app.snapshot_explorer.run_diff()
        win.update_idletasks()

        diff_body = app.snapshot_explorer.diff_text.get("1.0", tk.END)
        assert "-MAX_RETRIES = 3" in diff_body
        assert "+MAX_RETRIES = 5" in diff_body
        assert len(app.snapshot_explorer.diff_text.tag_ranges("diff_add")) >= 2
        assert len(app.snapshot_explorer.diff_text.tag_ranges("diff_del")) >= 2
    finally:
        app.shutdown()


def test_e2e_accidental_deletion_and_point_in_time_recovery(
    tk_master: tk.Tk,
    patched_env: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_work = tmp_path / "src_work"
    vault_dir = tmp_path / "vault_work"
    src_work.mkdir()
    vault_dir.mkdir()

    important_file = src_work / "important.py"
    original_content = "def critical_algorithm(x: int) -> int:\n    return x * 42\n"
    important_file.write_text(original_content, encoding="utf-8")

    job = BackupJob(
        job_id="job_recovery",
        name="Critical Work",
        source_dir=str(src_work),
        vault_dir=str(vault_dir),
        compression=CompressionMode.ZLIB,
    )
    save_jobs([job], state_dir=patched_env)

    # Mock modal confirmation dialogs for non-interactive E2E restore
    import src.gui.app as app_module

    monkeypatch.setattr(app_module.messagebox, "askyesnocancel", lambda *_a, **_kw: True)
    monkeypatch.setattr(app_module.messagebox, "showinfo", lambda *_a, **_kw: "ok")

    win = tk.Toplevel(tk_master)
    win.withdraw()
    app = BackupVaultStudioApp(win, state_dir=patched_env, enable_tray=True)
    try:
        # Trigger Backup Now via toolbar
        app.toolbar.btn_backup_now.invoke()
        _wait_and_drain(
            app,
            lambda: len(app.snapshot_explorer.timeline_tree.get_children()) == 1,
        )

        # Accidentally delete important.py
        important_file.unlink()
        assert not important_file.exists()

        # Restore single file from Snapshot 1 via app controller
        snap1 = app.snapshot_engine.list_snapshots(str(vault_dir))[0]
        app._handle_restore_file(snap1, "important.py")
        app._drain_queues()

        assert important_file.exists()
        assert important_file.read_text(encoding="utf-8") == original_content
    finally:
        app.shutdown()


def test_e2e_live_cryptographic_integrity_scrub_pass_then_corrupt_fail(
    tk_master: tk.Tk,
    patched_env: Path,
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "src_int"
    vault_dir = tmp_path / "vault_int"
    src_dir.mkdir()
    vault_dir.mkdir()
    (src_dir / "ledger.txt").write_text("Balance: 100000\n" * 20, encoding="utf-8")

    job = BackupJob("job_int", "Integrity Job", str(src_dir), str(vault_dir))
    save_jobs([job], state_dir=patched_env)

    win = tk.Toplevel(tk_master)
    win.withdraw()
    app = BackupVaultStudioApp(win, state_dir=patched_env, enable_tray=True)
    try:
        # Create initial snapshot
        app.toolbar.btn_backup_now.invoke()
        _wait_and_drain(
            app,
            lambda: len(app.snapshot_explorer.timeline_tree.get_children()) == 1,
        )

        # 1. Clean integrity scrub -> KPI shows VERIFIED
        app.toolbar.btn_verify.invoke()
        _wait_and_drain(
            app,
            lambda: "VERIFIED" in app.kpi_strip.card_integrity._value_lbl.cget("text"),
        )
        assert "VERIFIED" in app.kpi_strip.card_integrity._value_lbl.cget("text")

        # 2. Overwrite stored .blob with garbage bytes -> KPI flips to ISSUES FOUND + ERROR logged
        blobs = list(get_blobs_dir(vault_dir).rglob("*.blob"))
        assert len(blobs) == 1
        blobs[0].write_bytes(b"CORRUPT_GARBAGE_BYTES_ON_DISK")

        app.toolbar.btn_verify.invoke()
        _wait_and_drain(
            app,
            lambda: "ISSUES FOUND" in app.kpi_strip.card_integrity._value_lbl.cget("text"),
        )
        assert "ISSUES FOUND" in app.kpi_strip.card_integrity._value_lbl.cget("text")
        log_text = app.snapshot_explorer.log_text.get("1.0", tk.END)
        assert "ERROR" in log_text
        assert "Integrity scrub FAILED" in log_text
    finally:
        app.shutdown()


def test_e2e_pause_resume_daemon_and_tray_minimize_restore(
    tk_master: tk.Tk,
    patched_env: Path,
) -> None:
    win = tk.Toplevel(tk_master)
    win.deiconify()
    win.update_idletasks()
    app = BackupVaultStudioApp(win, state_dir=patched_env, enable_tray=True)
    try:
        assert app.daemon.state == DaemonState.RUNNING

        # Pause Daemon via toolbar
        app.toolbar.btn_toggle_daemon.invoke()
        app._drain_queues()
        assert app.daemon.state == DaemonState.PAUSED
        assert "PAUSED" in app.kpi_strip.card_daemon._value_lbl.cget("text")

        # Resume Daemon via toolbar
        app.toolbar.btn_toggle_daemon.invoke()
        app._drain_queues()
        assert app.daemon.state == DaemonState.RUNNING
        assert "WATCHING" in app.kpi_strip.card_daemon._value_lbl.cget("text")

        # Minimize to Tray -> window becomes withdrawn
        app.toolbar.btn_tray.invoke()
        win.update_idletasks()
        assert win.state() == "withdrawn"

        # Restore from Tray via tray queue action -> window returns to normal
        app._ui_action_queue.put(("show_window", None))
        app._drain_queues()
        win.update_idletasks()
        assert win.state() != "withdrawn"
    finally:
        app.shutdown()
