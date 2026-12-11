"""High-volume differential snapshot, rolling retention GC, and integrity stress benchmark."""

from __future__ import annotations

import random
import time
from pathlib import Path

from src.core.integrity_verifier import IntegrityVerifier
from src.core.retention_manager import RetentionManager
from src.core.snapshot_engine import SnapshotEngine, get_blobs_dir
from src.models.backup_models import BackupJob, CompressionMode


def test_200_file_25_snapshot_differential_stress_benchmark(tmp_path: Path) -> None:
    """Stress-test 200 files x 25 differential snapshots with rolling retention & integrity scrub."""
    src = tmp_path / "stress_workspace"
    vault = tmp_path / "stress_vault"
    src.mkdir()
    vault.mkdir()

    rng = random.Random(42)
    file_paths: list[Path] = []

    # Populate 200 files across 10 nested folders
    for folder_idx in range(10):
        folder = src / f"module_{folder_idx:02d}" / "sub"
        folder.mkdir(parents=True)
        for file_idx in range(20):
            fpath = folder / f"file_{file_idx:02d}.txt"
            fpath.write_text(
                f"Module {folder_idx} File {file_idx}\n" + ("payload_line\n" * 15),
                encoding="utf-8",
            )
            file_paths.append(fpath)

    assert len(file_paths) == 200

    job = BackupJob(
        job_id="stress-200",
        name="Stress Benchmark",
        source_dir=str(src),
        vault_dir=str(vault),
        max_snapshots=10,
        max_vault_mb=256,
        compression=CompressionMode.ZLIB,
    )

    engine = SnapshotEngine()
    retention = RetentionManager(engine)
    verifier = IntegrityVerifier()

    start_time = time.perf_counter()

    for iteration in range(25):
        # Modify 10 random files per iteration
        for target in rng.sample(file_paths, 10):
            target.write_text(
                f"Modified iteration {iteration} :: {target.name}\n" + ("updated_line\n" * 12),
                encoding="utf-8",
            )
        manifest = engine.create_snapshot(job, trigger="WATCHER", skip_if_unchanged=True)
        assert manifest is not None
        assert manifest.total_files == 200
        retention.enforce_retention(job)

    report = verifier.verify_vault(job)
    elapsed = time.perf_counter() - start_time

    surviving = engine.list_snapshots(str(vault))
    assert len(surviving) <= 10
    assert report.passed, f"Integrity issues found: {report.issues}"
    assert len(report.issues) == 0

    # Confirm zero orphan blobs remain on disk after GC
    live_hashes = {entry.sha256 for snap in surviving for entry in snap.files}
    disk_blobs = {p.stem for p in get_blobs_dir(vault).rglob("*.blob")}
    assert disk_blobs == live_hashes

    assert elapsed < 3.0, f"Stress benchmark took {elapsed:.2f}s (expected < 3.0s)"
