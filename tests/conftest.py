"""Pytest fixtures providing isolated temporary workspaces, vaults, and BackupJobs."""

from __future__ import annotations

from pathlib import Path
import tkinter as tk
from typing import Iterator
import pytest

from src.core.integrity_verifier import IntegrityVerifier
from src.core.restore_engine import RestoreEngine
from src.core.retention_manager import RetentionManager
from src.core.snapshot_engine import SnapshotEngine
from src.gui.styles import apply_vault_theme
from src.models.backup_models import BackupJob, CompressionMode


@pytest.fixture(scope="session")
def tk_session_root() -> Iterator[tk.Tk]:
    """Single session-scoped withdrawn Tk root to avoid Windows Tcl 8.6 reload errors."""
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
def workspace_dirs(tmp_path: Path) -> tuple[Path, Path]:
    """Create isolated source_dir and vault_dir populated with sample text & binary assets."""
    source_dir = tmp_path / "workspace"
    vault_dir = tmp_path / "vault"
    source_dir.mkdir(parents=True, exist_ok=True)
    vault_dir.mkdir(parents=True, exist_ok=True)

    (source_dir / "README.md").write_text(
        "# Project Notes\n\nInitial version of documentation.\nLine three.\n",
        encoding="utf-8",
    )
    sub = source_dir / "src"
    sub.mkdir()
    (sub / "calculator.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (sub / "logo.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xfe\xfd")

    # Excluded artifacts that should be skipped by default exclusions
    pycache = sub / "__pycache__"
    pycache.mkdir()
    (pycache / "calculator.cpython-314.pyc").write_bytes(b"\x00\x01compiled")
    (source_dir / "scratch.tmp").write_text("temporary data", encoding="utf-8")

    return source_dir, vault_dir


@pytest.fixture
def sample_job(workspace_dirs: tuple[Path, Path]) -> BackupJob:
    """Return a configured BackupJob pointing at the isolated temporary workspace."""
    source_dir, vault_dir = workspace_dirs
    return BackupJob(
        job_id="job-test-001",
        name="Unit Test Workspace",
        source_dir=str(source_dir),
        vault_dir=str(vault_dir),
        debounce_seconds=1,
        interval_minutes=0,
        max_snapshots=5,
        max_vault_mb=100,
        compression=CompressionMode.ZLIB,
        enabled=True,
    )


@pytest.fixture
def snapshot_engine() -> SnapshotEngine:
    return SnapshotEngine()


@pytest.fixture
def retention_manager(snapshot_engine: SnapshotEngine) -> RetentionManager:
    return RetentionManager(snapshot_engine)


@pytest.fixture
def restore_engine() -> RestoreEngine:
    return RestoreEngine()


@pytest.fixture
def integrity_verifier() -> IntegrityVerifier:
    return IntegrityVerifier()
