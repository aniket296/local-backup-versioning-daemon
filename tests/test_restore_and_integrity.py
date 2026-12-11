"""Unit tests for granular/full restore, unified text diffing, and integrity verification."""

from __future__ import annotations

import zlib
from pathlib import Path

from src.core.integrity_verifier import IntegrityVerifier
from src.core.restore_engine import RestoreEngine
from src.core.snapshot_engine import (
    MAGIC_ZLIB,
    SnapshotEngine,
    get_blob_path,
    get_manifests_dir,
)
from src.models.backup_models import BackupJob


def test_single_file_and_full_snapshot_restore(
    sample_job: BackupJob,
    snapshot_engine: SnapshotEngine,
    restore_engine: RestoreEngine,
    tmp_path: Path,
) -> None:
    source_dir = Path(sample_job.source_dir)
    snap1 = snapshot_engine.create_snapshot(sample_job)
    assert snap1 is not None

    # Mutate and delete files in source
    (source_dir / "README.md").write_text("overwritten accidentally", encoding="utf-8")
    (source_dir / "src" / "calculator.py").unlink()

    # Granular single-file restore
    single_dest = tmp_path / "recovered" / "calculator.py"
    restored_path = restore_engine.restore_single_file(
        sample_job.vault_dir, snap1, "src/calculator.py", str(single_dest)
    )
    assert Path(restored_path).exists()
    assert "def add(a: int, b: int)" in Path(restored_path).read_text(encoding="utf-8")

    # Full snapshot restore
    full_dest = tmp_path / "full_recovery"
    count = restore_engine.restore_full_snapshot(sample_job.vault_dir, snap1, str(full_dest))
    assert count == 3
    assert "Initial version" in (full_dest / "README.md").read_text(encoding="utf-8")
    assert (full_dest / "src" / "logo.bin").read_bytes().startswith(b"\x89PNG")


def test_version_text_and_binary_diff(
    sample_job: BackupJob,
    snapshot_engine: SnapshotEngine,
    restore_engine: RestoreEngine,
) -> None:
    source_dir = Path(sample_job.source_dir)
    snap1 = snapshot_engine.create_snapshot(sample_job)
    assert snap1 is not None

    (source_dir / "src" / "calculator.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b + 1\n",
        encoding="utf-8",
    )
    snap2 = snapshot_engine.create_snapshot(sample_job)
    assert snap2 is not None

    text_diff = restore_engine.diff_file_versions(
        sample_job.vault_dir, snap1, snap2, "src/calculator.py"
    )
    assert "-    return a + b" in text_diff
    assert "+    return a + b + 1" in text_diff

    binary_diff = restore_engine.diff_file_versions(
        sample_job.vault_dir, snap1, snap2, "src/logo.bin"
    )
    assert "Binary file" in binary_diff

    unchanged_diff = restore_engine.diff_file_versions(
        sample_job.vault_dir, snap1, snap2, "README.md"
    )
    assert "No differences" in unchanged_diff


def test_integrity_verifier_clean_and_corrupted_states(
    sample_job: BackupJob,
    snapshot_engine: SnapshotEngine,
    integrity_verifier: IntegrityVerifier,
) -> None:
    snap1 = snapshot_engine.create_snapshot(sample_job)
    assert snap1 is not None

    # 1. Clean vault passes
    clean_report = integrity_verifier.verify_vault(sample_job)
    assert clean_report.passed
    assert clean_report.snapshots_checked == 1
    assert clean_report.blobs_verified == 3
    assert clean_report.issues == []

    # 2. HASH_MISMATCH (valid compressed stream, tampered content)
    entry_a = snap1.files[0]
    blob_a = get_blob_path(sample_job.vault_dir, entry_a.sha256)
    original_a = blob_a.read_bytes()
    blob_a.write_bytes(MAGIC_ZLIB + zlib.compress(b"corrupted bytes on disk"))

    report_hash = integrity_verifier.verify_vault(sample_job)
    assert not report_hash.passed
    assert any(i.issue_type == "HASH_MISMATCH" for i in report_hash.issues)
    blob_a.write_bytes(original_a)

    # 3. DECOMPRESS_ERROR (corrupt compressed bytes)
    blob_a.write_bytes(MAGIC_ZLIB + b"not-valid-zlib-stream")
    report_decomp = integrity_verifier.verify_vault(sample_job)
    assert not report_decomp.passed
    assert any(i.issue_type == "DECOMPRESS_ERROR" for i in report_decomp.issues)
    blob_a.write_bytes(original_a)

    # 4. MISSING_BLOB
    blob_a.unlink()
    report_missing = integrity_verifier.verify_vault(sample_job)
    assert not report_missing.passed
    assert any(i.issue_type == "MISSING_BLOB" for i in report_missing.issues)
    blob_a.write_bytes(original_a)

    # 5. CORRUPT_MANIFEST
    corrupt_mf = get_manifests_dir(sample_job.vault_dir) / "snap_broken.json"
    corrupt_mf.write_text("{not valid json", encoding="utf-8")
    report_mf = integrity_verifier.verify_vault(sample_job)
    assert not report_mf.passed
    assert any(i.issue_type == "CORRUPT_MANIFEST" for i in report_mf.issues)
