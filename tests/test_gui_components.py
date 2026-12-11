"""Automated Tkinter/TTK frontend component & interaction tests."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Iterator

import pytest

from src.gui.components.job_list import JobConfigWizard, JobListPanel
from src.gui.components.kpi_strip import KpiStrip
from src.gui.components.snapshot_explorer import SnapshotExplorer
from src.gui.components.toolbar import StudioToolbar
from src.gui.styles import COLORS, apply_vault_theme, format_bytes
from src.models.backup_models import (
    BackupJob,
    CompressionMode,
    DaemonEvent,
    DaemonState,
    FileEntry,
    SnapshotManifest,
)
from src.utils.config import AppSettings


@pytest.fixture(scope="module")
def tk_app_root() -> Iterator[tk.Tk]:
    """Create a single withdrawn, themed Tk root for the module and destroy cleanly at teardown."""
    root = tk.Tk()
    root.withdraw()
    apply_vault_theme(root)
    try:
        yield root
    finally:
        try:
            root.update_idletasks()
            root.destroy()
        except tk.TclError:
            pass


@pytest.fixture
def tk_root(tk_app_root: tk.Tk) -> Iterator[tk.Frame]:
    """Provide an isolated child container frame per test and destroy all test widgets in finally."""
    container = tk.Frame(tk_app_root)
    container.pack(fill=tk.BOTH, expand=True)
    try:
        yield container
    finally:
        try:
            container.destroy()
            tk_app_root.update_idletasks()
        except tk.TclError:
            pass


# ---------------------------------------------------------------------------
# 2.1 Toolbar & Vault KPI Strip
# ---------------------------------------------------------------------------
def test_toolbar_renders_and_fires_all_callbacks(tk_root: tk.Tk) -> None:
    fired: list[str] = []
    toolbar = StudioToolbar(
        tk_root,
        on_add_job=lambda: fired.append("add_job"),
        on_backup_now=lambda: fired.append("backup_now"),
        on_seed_demo=lambda: fired.append("seed_demo"),
        on_toggle_daemon=lambda: fired.append("toggle_daemon"),
        on_verify_integrity=lambda: fired.append("verify_integrity"),
        on_minimize_tray=lambda: fired.append("minimize_tray"),
    )
    toolbar.pack(fill=tk.X)
    tk_root.update_idletasks()

    toolbar.btn_add_job.invoke()
    toolbar.btn_backup_now.invoke()
    toolbar.btn_seed_demo.invoke()
    toolbar.btn_toggle_daemon.invoke()
    toolbar.btn_verify.invoke()
    toolbar.btn_tray.invoke()

    assert fired == [
        "add_job",
        "backup_now",
        "seed_demo",
        "toggle_daemon",
        "verify_integrity",
        "minimize_tray",
    ]

    toolbar.set_daemon_paused(True)
    assert "Resume" in toolbar.btn_toggle_daemon.cget("text")
    toolbar.set_daemon_paused(False)
    assert "Pause" in toolbar.btn_toggle_daemon.cget("text")


def test_kpi_strip_updates_across_all_states(tk_root: tk.Tk) -> None:
    kpi = KpiStrip(tk_root)
    kpi.pack(fill=tk.X)
    tk_root.update_idletasks()

    # RUNNING + 78.5% saved + VERIFIED
    kpi.update_metrics(
        active_jobs=2,
        total_jobs=3,
        total_snapshots=18,
        space_saved_pct=78.5,
        physical_bytes=524288,
        daemon_state=DaemonState.RUNNING,
        integrity_status="VERIFIED",
        integrity_detail="42 blobs verified",
    )
    tk_root.update_idletasks()
    assert kpi.card_jobs._value_lbl.cget("text") == "2 / 3"
    assert kpi.card_snapshots._value_lbl.cget("text") == "18"
    assert kpi.card_space._value_lbl.cget("text") == "78.5%"
    assert "WATCHING" in kpi.card_daemon._value_lbl.cget("text")
    assert "VERIFIED" in kpi.card_integrity._value_lbl.cget("text")

    # PAUSED + 0% saved + ISSUES
    kpi.update_metrics(
        active_jobs=0,
        total_jobs=1,
        total_snapshots=0,
        space_saved_pct=0.0,
        physical_bytes=0,
        daemon_state=DaemonState.PAUSED,
        integrity_status="ISSUES",
        integrity_detail="2 issues found",
    )
    tk_root.update_idletasks()
    assert "PAUSED" in kpi.card_daemon._value_lbl.cget("text")
    assert "ISSUES FOUND" in kpi.card_integrity._value_lbl.cget("text")
    assert kpi.card_space._value_lbl.cget("text") == "0.0%"

    # STOPPED + UNCHECKED
    kpi.update_metrics(
        active_jobs=0,
        total_jobs=0,
        total_snapshots=0,
        space_saved_pct=0.0,
        physical_bytes=0,
        daemon_state=DaemonState.STOPPED,
        integrity_status="UNCHECKED",
    )
    tk_root.update_idletasks()
    assert "STOPPED" in kpi.card_daemon._value_lbl.cget("text")
    assert "UNCHECKED" in kpi.card_integrity._value_lbl.cget("text")
    assert format_bytes(1536) == "1.5 KB"


# ---------------------------------------------------------------------------
# 2.2 Watched Directory Job List & Configuration Wizard
# ---------------------------------------------------------------------------
def test_job_list_renders_enabled_disabled_and_fires_actions(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    selected_jobs: list[BackupJob | None] = []
    edited: list[str] = []
    removed: list[str] = []
    opened: list[str] = []

    panel = JobListPanel(
        tk_root,
        on_select_job=selected_jobs.append,
        on_edit_job=lambda j: edited.append(j.job_id),
        on_remove_job=lambda j: removed.append(j.job_id),
        on_open_vault=lambda j: opened.append(j.job_id),
    )
    panel.pack(fill=tk.BOTH, expand=True)

    j1 = BackupJob(
        job_id="j1",
        name="Alpha Docs",
        source_dir=str(tmp_path / "src1"),
        vault_dir=str(tmp_path / "v1"),
        enabled=True,
        last_snapshot_at="2026-12-11T12:00:00Z",
    )
    j2 = BackupJob(
        job_id="j2",
        name="Beta Archive",
        source_dir=str(tmp_path / "src2"),
        vault_dir=str(tmp_path / "v2"),
        enabled=False,
    )

    panel.set_jobs([j1, j2])
    tk_root.update_idletasks()

    assert panel.get_selected_job() == j1
    row1_text = panel.tree.item("j1", "values")[0]
    row2_text = panel.tree.item("j2", "values")[0]
    assert "🟢" in row1_text and "Alpha Docs" in row1_text
    assert "⚪" in row2_text and "Beta Archive" in row2_text

    # Switch selection to j2 and fire action buttons
    panel.tree.selection_set("j2")
    panel.tree.event_generate("<<TreeviewSelect>>")
    tk_root.update()
    assert panel.get_selected_job() == j2
    assert "Beta Archive" in row2_text

    panel.btn_edit.invoke()
    panel.btn_remove.invoke()
    panel.btn_open_vault.invoke()
    assert edited == ["j2"]
    assert removed == ["j2"]
    assert opened == ["j2"]

    # Empty list disables buttons cleanly
    panel.set_jobs([])
    tk_root.update_idletasks()
    assert panel.get_selected_job() is None
    assert str(panel.btn_edit.cget("state")) == "disabled"


def test_job_config_wizard_validation_and_build(tk_root: tk.Tk, tmp_path: Path) -> None:
    valid_src = tmp_path / "valid_src"
    valid_src.mkdir()
    valid_vault = tmp_path / "valid_vault"

    wiz = JobConfigWizard(tk_root, AppSettings())
    wiz.withdraw()
    try:
        tk_root.update_idletasks()

        # 1. Empty job name rejected
        wiz.name_var.set("")
        wiz.source_var.set(str(valid_src))
        wiz.vault_var.set(str(valid_vault))
        job, err = wiz.validate_and_build()
        assert job is None and err is not None and "Job Name" in err

        # 2. Missing source directory rejected
        wiz.name_var.set("My Backup")
        wiz.source_var.set(str(tmp_path / "does_not_exist"))
        job, err = wiz.validate_and_build()
        assert job is None and err is not None and "Source Directory" in err

        # 3. Empty vault directory rejected
        wiz.source_var.set(str(valid_src))
        wiz.vault_var.set("")
        job, err = wiz.validate_and_build()
        assert job is None and err is not None and "Vault Directory" in err

        # 4. Negative debounce / retention / interval / non-integers rejected
        wiz.vault_var.set(str(valid_vault))
        wiz.debounce_var.set("-5")
        job, err = wiz.validate_and_build()
        assert job is None and err is not None

        wiz.debounce_var.set("5")
        wiz.interval_var.set("-1")
        job, err = wiz.validate_and_build()
        assert job is None and err is not None

        wiz.interval_var.set("0")
        wiz.max_snaps_var.set("0")
        job, err = wiz.validate_and_build()
        assert job is None and err is not None

        wiz.max_snaps_var.set("10")
        wiz.max_vault_var.set("abc")
        job, err = wiz.validate_and_build()
        assert job is None and err is not None

        # 5. Valid configuration builds BackupJob cleanly
        wiz.max_vault_var.set("512")
        wiz.compression_var.set("lzma")
        wiz.preset_var.set("Documents Only")
        wiz._on_preset_selected(tk.Event())
        assert "*.bak" in wiz.excludes_var.get()

        job, err = wiz.validate_and_build()
        assert err is None and job is not None
        assert job.name == "My Backup"
        assert job.compression == CompressionMode.LZMA
        assert job.max_snapshots == 10
        assert job.max_vault_mb == 512
    finally:
        wiz.destroy()


# ---------------------------------------------------------------------------
# 2.3 Tabbed Snapshot & Recovery Explorer
# ---------------------------------------------------------------------------
def test_snapshot_explorer_all_four_tabs(tk_root: tk.Tk) -> None:
    restored_full: list[str] = []
    restored_files: list[tuple[str, str]] = []

    sample_diff = (
        "--- src/engine.py (snap_01)\n"
        "+++ src/engine.py (snap_02)\n"
        "@@ -1,3 +1,3 @@\n"
        " def run():\n"
        "-    return 1\n"
        "+    return 2\n"
    )

    explorer = SnapshotExplorer(
        tk_root,
        on_restore_full=lambda snap: restored_full.append(snap.snapshot_id),
        on_restore_file=lambda snap, rel: restored_files.append((snap.snapshot_id, rel)),
        on_compute_diff=lambda o, n, p: sample_diff,
    )
    explorer.pack(fill=tk.BOTH, expand=True)

    fe1 = FileEntry("src/engine.py", "aaaa1111bbbb2222", 1024, 512, 100.0, CompressionMode.ZLIB)
    fe2 = FileEntry("docs/guide.md", "cccc3333dddd4444", 2048, 700, 100.0, CompressionMode.ZLIB)

    s1 = SnapshotManifest(
        "snap_01", "j1", "Demo", "2026-12-11T10:00:00Z", "MANUAL",
        CompressionMode.ZLIB, 2, 2, 0, 3072, 1212, [fe1, fe2],
    )
    s2 = SnapshotManifest(
        "snap_02", "j1", "Demo", "2026-12-11T10:05:00Z", "WATCHER",
        CompressionMode.ZLIB, 2, 1, 1, 3072, 512, [fe1, fe2],
    )

    explorer.set_snapshots("Demo", [s2, s1])
    tk_root.update_idletasks()

    # Tab 1: Snapshot Timeline newest-first
    children = explorer.timeline_tree.get_children()
    assert children == ("snap_02", "snap_01")
    vals = explorer.timeline_tree.item("snap_02", "values")
    assert vals[2] == "WATCHER"
    assert vals[3] == 2 or vals[3] == "2"

    explorer.btn_restore_full.invoke()
    assert restored_full == ["snap_02"]

    # Tab 2: Switch via Inspect Files button, test search filtering & Restore Selected File
    explorer.btn_inspect_files.invoke()
    tk_root.update()
    assert len(explorer.files_tree.get_children()) == 2
    explorer.file_search_var.set("engine.py")
    tk_root.update_idletasks()
    assert explorer.files_tree.get_children() == ("src/engine.py",)

    explorer.files_tree.selection_set("src/engine.py")
    explorer._on_file_select(tk.Event())
    tk_root.update()
    explorer.btn_restore_file.invoke()
    assert restored_files == [("snap_02", "src/engine.py")]

    # Tab 3: Version Text Diff syntax tags (+ Emerald, - Crimson, @@ Azure)
    explorer.run_diff()
    tk_root.update_idletasks()
    assert len(explorer.diff_text.tag_ranges("diff_add")) >= 2
    assert len(explorer.diff_text.tag_ranges("diff_del")) >= 2
    assert len(explorer.diff_text.tag_ranges("diff_hunk")) >= 2
    assert explorer.diff_text.tag_cget("diff_add", "foreground") == COLORS["accent_emerald"]
    assert explorer.diff_text.tag_cget("diff_del", "foreground") == COLORS["accent_crimson"]
    assert explorer.diff_text.tag_cget("diff_hunk", "foreground") == COLORS["accent_azure"]

    # Tab 4: Live Daemon & Integrity Log chronological rendering & level tags
    for lvl, msg in [
        ("INFO", "Watcher started"),
        ("SUCCESS", "Snapshot created"),
        ("WARN", "Daemon paused"),
        ("ERROR", "Hash mismatch detected"),
    ]:
        explorer.append_event(DaemonEvent("2026-12-11 10:05:00 UTC", lvl, "Demo", msg))
    tk_root.update_idletasks()

    log_body = explorer.log_text.get("1.0", tk.END)
    assert log_body.index("Watcher started") < log_body.index("Hash mismatch detected")
    for tag in ("INFO", "SUCCESS", "WARN", "ERROR"):
        assert len(explorer.log_text.tag_ranges(tag)) >= 2

    explorer.clear_log()
    assert explorer.log_text.get("1.0", tk.END).strip() == ""
