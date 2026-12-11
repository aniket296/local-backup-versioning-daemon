"""Unit tests for SHA-256 differential snapshots, compression codecs, and retention GC."""

from __future__ import annotations

import os
from pathlib import Path
import pytest

from src.core.restore_engine import RestoreEngine
from src.core.retention_manager import RetentionManager
from src.core.snapshot_engine import SnapshotEngine, get_blobs_dir
from src.models.backup_models import BackupJob, CompressionMode


@pytest.mark.parametrize("mode", [CompressionMode.ZLIB, CompressionMode.LZMA])
def test_snapshot_codecs_and_deduplication(
    sample_job: BackupJob,
    snapshot_engine: SnapshotEngine,
    mode: CompressionMode,
) -> None:
    sample_job.compression = mode
    source_dir = Path(sample_job.source_dir)

    snap1 = snapshot_engine.create_snapshot(sample_job, trigger="MANUAL")
    assert snap1 is not None
    assert snap1.compression == mode
    assert snap1.total_files == 3  # README.md, src/calculator.py, src/logo.bin
    assert snap1.changed_files == 3
    assert snap1.deduplicated_files == 0

    # Unchanged workspace should be skipped when skip_if_unchanged=True
    skipped = snapshot_engine.create_snapshot(
        sample_job, trigger="WATCHER", skip_if_unchanged=True
    )
    assert skipped is None

    # Modify one file and add one duplicate file with identical content
    (source_dir / "README.md").write_text("# Project Notes\n\nUpdated content.\n", encoding="utf-8")
    (source_dir / "README_copy.md").write_text(
        "# Project Notes\n\nUpdated content.\n", encoding="utf-8"
    )

    snap2 = snapshot_engine.create_snapshot(sample_job, trigger="WATCHER", skip_if_unchanged=True)
    assert snap2 is not None
    assert snap2.total_files == 4
    # Only 1 new unique blob written (README.md); README_copy.md + 2 unchanged files are deduplicated
    assert snap2.changed_files == 1
    assert snap2.deduplicated_files == 3

    stats = snapshot_engine.get_vault_stats(sample_job.vault_dir)
    assert stats["total_snapshots"] == 2
    assert stats["total_unique_blobs"] == 4


def test_vault_inside_source_does_not_recurse(tmp_path: Path, snapshot_engine: SnapshotEngine) -> None:
    source_dir = tmp_path / "project"
    nested_vault = source_dir / ".backup_vault"
    source_dir.mkdir()
    (source_dir / "notes.txt").write_text("safe content", encoding="utf-8")

    job = BackupJob(
        job_id="nested-job",
        name="Nested Vault",
        source_dir=str(source_dir),
        vault_dir=str(nested_vault),
    )

    s1 = snapshot_engine.create_snapshot(job)
    s2 = snapshot_engine.create_snapshot(job)
    assert s1 is not None and s2 is not None
    assert s1.total_files == 1
    assert s2.total_files == 1
    assert [f.relative_path for f in s2.files] == ["notes.txt"]


def test_retention_pruning_and_mark_and_sweep_gc(
    sample_job: BackupJob,
    snapshot_engine: SnapshotEngine,
    retention_manager: RetentionManager,
    restore_engine: RestoreEngine,
    tmp_path: Path,
) -> None:
    source_dir = Path(sample_job.source_dir)
    sample_job.max_snapshots = 2

    # Create 4 distinct versions of README.md
    for version in range(1, 5):
        (source_dir / "README.md").write_text(
            f"# Project Notes v{version}\n" + ("data line\n" * 20),
            encoding="utf-8",
        )
        snap = snapshot_engine.create_snapshot(sample_job, trigger="MANUAL")
        assert snap is not None

    assert len(snapshot_engine.list_snapshots(sample_job.vault_dir)) == 4

    pruned, reclaimed_blobs, reclaimed_bytes = retention_manager.enforce_retention(sample_job)
    assert pruned == 2
    assert reclaimed_blobs == 2  # v1 and v2 blobs of README.md should be swept
    assert reclaimed_bytes > 0

    surviving = snapshot_engine.list_snapshots(sample_job.vault_dir)
    assert len(surviving) == 2

    # Verify surviving snapshots are 100% intact and restorable
    restore_dir = tmp_path / "restored_latest"
    restored = restore_engine.restore_full_snapshot(
        sample_job.vault_dir, surviving[0], str(restore_dir)
    )
    assert restored == 3
    assert "v4" in (restore_dir / "README.md").read_text(encoding="utf-8")

    # Verify blob count on disk matches unique live hashes in surviving snapshots
    live_hashes = {entry.sha256 for m in surviving for entry in m.files}
    disk_blobs = list(get_blobs_dir(sample_job.vault_dir).rglob("*.blob"))
    assert len(disk_blobs) == len(live_hashes)


def test_retention_enforces_max_vault_mb_preserving_newest(
    tmp_path: Path,
    snapshot_engine: SnapshotEngine,
    retention_manager: RetentionManager,
) -> None:
    source_dir = tmp_path / "src_big"
    vault_dir = tmp_path / "vault_big"
    source_dir.mkdir()
    vault_dir.mkdir()

    job = BackupJob(
        job_id="size-cap",
        name="Size Cap Job",
        source_dir=str(source_dir),
        vault_dir=str(vault_dir),
        max_snapshots=10,
        max_vault_mb=1,  # 1 MB cap
    )

    # Write 3 incompressible random ~700 KB files across 3 snapshots (~2.1 MB total)
    for idx in range(3):
        (source_dir / "random.bin").write_bytes(os.urandom(700 * 1024))
        assert snapshot_engine.create_snapshot(job) is not None

    pruned, reclaimed_blobs, _ = retention_manager.enforce_retention(job)
    assert pruned >= 1
    assert reclaimed_blobs >= 1

    surviving = snapshot_engine.list_snapshots(str(vault_dir))
    # Must always preserve at least 1 newest snapshot
    assert len(surviving) >= 1
