"""Deep-coverage backend edge-case tests for snapshot, retention, restore, integrity, and daemon."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from src.core.integrity_verifier import IntegrityVerifier
from src.core.restore_engine import RestoreEngine
from src.core.retention_manager import RetentionManager
from src.core.snapshot_engine import (
    MAGIC_LZMA,
    MAGIC_ZLIB,
    SnapshotEngine,
    get_blob_path,
    get_blobs_dir,
    get_manifests_dir,
)
from src.core.watcher_daemon import DebouncedBackupDaemon
from src.models.backup_models import BackupJob, CompressionMode, DaemonEvent, DaemonState
from src.utils.pattern_matcher import DEFAULT_EXCLUSION_PRESETS, should_exclude


# ---------------------------------------------------------------------------
# 1.1 Differential Snapshot Engine & Vault Edge Cases
# ---------------------------------------------------------------------------
def test_compression_codec_switching_coexistence(tmp_path: Path) -> None:
    src = tmp_path / "src"
    vault = tmp_path / "vault"
    src.mkdir()
    vault.mkdir()

    (src / "alpha.txt").write_text("zlib compressed content\n" * 40, encoding="utf-8")
    job = BackupJob(
        job_id="codec-switch",
        name="Codec Switch",
        source_dir=str(src),
        vault_dir=str(vault),
        compression=CompressionMode.ZLIB,
    )

    eng = SnapshotEngine()
    rst = RestoreEngine()
    ver = IntegrityVerifier()

    snap1 = eng.create_snapshot(job, trigger="MANUAL")
    assert snap1 is not None
    alpha_blob = get_blob_path(vault, snap1.files[0].sha256)
    assert alpha_blob.read_bytes()[:4] == MAGIC_ZLIB

    # Switch same job to LZMA and add a new file
    job.compression = CompressionMode.LZMA
    (src / "beta.txt").write_text("lzma compressed content\n" * 40, encoding="utf-8")
    snap2 = eng.create_snapshot(job, trigger="MANUAL")
    assert snap2 is not None
    beta_entry = next(f for f in snap2.files if f.relative_path == "beta.txt")
    beta_blob = get_blob_path(vault, beta_entry.sha256)
    assert beta_blob.read_bytes()[:4] == MAGIC_LZMA

    # Both codecs restore seamlessly from the mixed vault
    out_dir = tmp_path / "restored_mixed"
    count = rst.restore_full_snapshot(str(vault), snap2, str(out_dir))
    assert count == 2
    assert (out_dir / "alpha.txt").read_text(encoding="utf-8") == "zlib compressed content\n" * 40
    assert (out_dir / "beta.txt").read_text(encoding="utf-8") == "lzma compressed content\n" * 40
    assert ver.verify_vault(job).passed


def test_zero_byte_binary_deep_nested_and_unicode_files(tmp_path: Path) -> None:
    src = tmp_path / "src_special"
    vault = tmp_path / "vault_special"
    src.mkdir()
    vault.mkdir()

    empty_file = src / "empty.txt"
    empty_file.write_bytes(b"")

    bin_payload = os.urandom(4096)
    bin_file = src / "a" / "b" / "c" / "d" / "payload.bin"
    bin_file.parent.mkdir(parents=True)
    bin_file.write_bytes(bin_payload)

    unicode_file = src / "docs" / "résumé_日本語.txt"
    unicode_file.parent.mkdir(parents=True)
    unicode_content = "Café — 日本語テスト — Naïve résumé"
    unicode_file.write_text(unicode_content, encoding="utf-8")

    job = BackupJob("special-1", "Special Files", str(src), str(vault))
    eng = SnapshotEngine()
    rst = RestoreEngine()
    ver = IntegrityVerifier()

    snap = eng.create_snapshot(job)
    assert snap is not None
    assert snap.total_files == 3

    rec = tmp_path / "recovered_special"
    restored = rst.restore_full_snapshot(str(vault), snap, str(rec))
    assert restored == 3
    assert (rec / "empty.txt").read_bytes() == b""
    assert (rec / "a" / "b" / "c" / "d" / "payload.bin").read_bytes() == bin_payload
    assert (rec / "docs" / "résumé_日本語.txt").read_text(encoding="utf-8") == unicode_content
    assert ver.verify_vault(job).passed


def test_vault_inside_source_three_consecutive_snapshots(tmp_path: Path) -> None:
    src = tmp_path / "project_root"
    vault = src / "_backup_vault"
    src.mkdir()
    (src / "main.py").write_text("print('v1')\n", encoding="utf-8")

    job = BackupJob("nested-3x", "Nested 3x", str(src), str(vault))
    eng = SnapshotEngine()

    for idx in range(1, 4):
        (src / "main.py").write_text(f"print('v{idx}')\n", encoding="utf-8")
        snap = eng.create_snapshot(job)
        assert snap is not None
        rel_paths = [f.relative_path for f in snap.files]
        assert rel_paths == ["main.py"]
        assert not any(p.startswith("_backup_vault") for p in rel_paths)
        assert not any(p.endswith(".blob") or p.endswith(".json") for p in rel_paths)


def test_unchanged_skip_deletion_and_empty_source(tmp_path: Path) -> None:
    src = tmp_path / "empty_src"
    vault = tmp_path / "empty_vault"
    src.mkdir()
    vault.mkdir()

    job = BackupJob("empty-1", "Empty Source", str(src), str(vault))
    eng = SnapshotEngine()

    # Empty source directory snapshots cleanly
    s0 = eng.create_snapshot(job, skip_if_unchanged=True)
    assert s0 is not None
    assert s0.total_files == 0

    # Still empty -> skipped
    assert eng.create_snapshot(job, skip_if_unchanged=True) is None

    # Add a file -> new snapshot created
    (src / "note.txt").write_text("v1", encoding="utf-8")
    s1 = eng.create_snapshot(job, skip_if_unchanged=True)
    assert s1 is not None and s1.total_files == 1

    # Unchanged -> skipped
    assert eng.create_snapshot(job, skip_if_unchanged=True) is None

    # Modify file -> new snapshot
    (src / "note.txt").write_text("v2", encoding="utf-8")
    s2 = eng.create_snapshot(job, skip_if_unchanged=True)
    assert s2 is not None and s2.total_files == 1

    # Delete file -> new snapshot (0 files)
    (src / "note.txt").unlink()
    s3 = eng.create_snapshot(job, skip_if_unchanged=True)
    assert s3 is not None and s3.total_files == 0


def test_exclusion_pattern_positive_and_negative_edge_cases() -> None:
    patterns = DEFAULT_EXCLUSION_PRESETS["Python / Node Dev"]

    # Positives
    assert should_exclude(r"src\__pycache__\mod.pyc", patterns)
    assert should_exclude(r"apps\web\node_modules\lodash\index.js", patterns)
    assert should_exclude(r".venv\Scripts\python.exe", patterns)
    assert should_exclude("cache/session.tmp", patterns)
    assert should_exclude("server/error.log", patterns)

    # Negatives (similarly named legitimate files must NOT be excluded)
    assert not should_exclude("not_tmp.txt", patterns)
    assert not should_exclude("my_venv_notes.md", patterns)
    assert not should_exclude("docs/node_modules_guide.md", patterns)
    assert not should_exclude("src/logger.py", patterns)
    assert not should_exclude("README.md", patterns)


# ---------------------------------------------------------------------------
# 1.2 Rolling Retention GC, Restore/Diff & Integrity Verifier Edge Cases
# ---------------------------------------------------------------------------
def test_retention_preserves_shared_deduped_blobs_and_passes_integrity(tmp_path: Path) -> None:
    src = tmp_path / "src_ret"
    vault = tmp_path / "vault_ret"
    src.mkdir()
    vault.mkdir()

    shared_text = "Shared immutable reference file.\n" * 30
    (src / "shared.txt").write_text(shared_text, encoding="utf-8")

    job = BackupJob("ret-dedup", "Retention Dedup", str(src), str(vault), max_snapshots=2)
    eng = SnapshotEngine()
    ret = RetentionManager(eng)
    rst = RestoreEngine()
    ver = IntegrityVerifier()

    for i in range(1, 7):
        (src / "changing.txt").write_text(f"Iteration {i} payload\n" * 20, encoding="utf-8")
        assert eng.create_snapshot(job) is not None

    assert len(eng.list_snapshots(str(vault))) == 6

    pruned, reclaimed_blobs, reclaimed_bytes = ret.enforce_retention(job)
    assert pruned == 4
    assert reclaimed_blobs == 4  # changing.txt versions 1..4 reclaimed
    assert reclaimed_bytes > 0

    surviving = eng.list_snapshots(str(vault))
    assert len(surviving) == 2

    # Both surviving snapshots (5 & 6) restore cleanly with shared.txt intact
    for idx, snap in enumerate(surviving):
        rec_dir = tmp_path / f"rec_{idx}"
        assert rst.restore_full_snapshot(str(vault), snap, str(rec_dir)) == 2
        assert (rec_dir / "shared.txt").read_text(encoding="utf-8") == shared_text

    # Integrity scrub passes with 0 issues
    report = ver.verify_vault(job)
    assert report.passed
    assert report.snapshots_checked == 2
    assert report.blobs_verified == 3  # shared.txt + v5 + v6


def test_retention_max_snapshots_one_and_tight_mb_budget_preserves_newest(tmp_path: Path) -> None:
    src = tmp_path / "src_tight"
    vault = tmp_path / "vault_tight"
    src.mkdir()
    vault.mkdir()

    job = BackupJob(
        "tight-1",
        "Tight Budget",
        str(src),
        str(vault),
        max_snapshots=1,
        max_vault_mb=1,
    )
    eng = SnapshotEngine()
    ret = RetentionManager(eng)

    for i in range(3):
        (src / "blob.bin").write_bytes(os.urandom(1200 * 1024))  # 1.2 MB > 1 MB cap
        assert eng.create_snapshot(job) is not None

    pruned, reclaimed_blobs, _ = ret.enforce_retention(job)
    assert pruned == 2
    assert reclaimed_blobs == 2
    surviving = eng.list_snapshots(str(vault))
    # Sole remaining newest snapshot MUST always be preserved
    assert len(surviving) == 1


def test_restore_nested_mtime_and_diff_all_cases(tmp_path: Path) -> None:
    src = tmp_path / "src_diff"
    vault = tmp_path / "vault_diff"
    src.mkdir()
    vault.mkdir()

    f_mod = src / "code.py"
    f_same = src / "same.txt"
    f_del = src / "deleted.txt"
    f_bin = src / "img.bin"

    f_mod.write_text("x = 1\ny = 2\n", encoding="utf-8")
    f_same.write_text("constant\n", encoding="utf-8")
    f_del.write_text("will be removed\n", encoding="utf-8")
    f_bin.write_bytes(b"\x00\x01\x02\x80\xff\xfe")

    fixed_mtime = 1700000000.0
    os.utime(f_mod, (fixed_mtime, fixed_mtime))

    job = BackupJob("diff-1", "Diff Cases", str(src), str(vault))
    eng = SnapshotEngine()
    rst = RestoreEngine()

    s1 = eng.create_snapshot(job)
    assert s1 is not None

    # Mutate for s2
    f_mod.write_text("x = 1\ny = 99\nz = 3\n", encoding="utf-8")
    f_del.unlink()
    (src / "added.txt").write_text("brand new line\n", encoding="utf-8")
    s2 = eng.create_snapshot(job)
    assert s2 is not None

    # Single-file restore into non-existent nested target preserves mtime
    nested_target = tmp_path / "deep" / "nested" / "dir" / "code_restored.py"
    rst.restore_single_file(str(vault), s1, "code.py", str(nested_target))
    assert nested_target.exists()
    assert abs(nested_target.stat().st_mtime - fixed_mtime) < 2.0

    # (a) Modified UTF-8 text
    d_mod = rst.diff_file_versions(str(vault), s1, s2, "code.py")
    assert "-y = 2" in d_mod and "+y = 99" in d_mod and "@@" in d_mod

    # (b) Identical versions
    d_same = rst.diff_file_versions(str(vault), s1, s2, "same.txt")
    assert "No differences" in d_same

    # (c) Binary file
    d_bin = rst.diff_file_versions(str(vault), s1, s2, "img.bin")
    assert "Binary file" in d_bin

    # (d) File added in newer snapshot & file deleted from older snapshot
    d_add = rst.diff_file_versions(str(vault), s1, s2, "added.txt")
    assert "+brand new line" in d_add

    d_del = rst.diff_file_versions(str(vault), s1, s2, "deleted.txt")
    assert "-will be removed" in d_del


def test_integrity_tampering_matrix(tmp_path: Path) -> None:
    src = tmp_path / "src_tamper"
    vault = tmp_path / "vault_tamper"
    src.mkdir()
    vault.mkdir()
    (src / "a.txt").write_text("critical financial ledger " * 50, encoding="utf-8")

    job = BackupJob("tamper-1", "Tamper Matrix", str(src), str(vault))
    eng = SnapshotEngine()
    ver = IntegrityVerifier()

    snap = eng.create_snapshot(job)
    assert snap is not None
    blob_path = get_blob_path(vault, snap.files[0].sha256)
    original_bytes = blob_path.read_bytes()

    # 1. Flip 1 byte inside stored blob payload -> HASH_MISMATCH or DECOMPRESS_ERROR
    corrupted = bytearray(original_bytes)
    corrupted[-1] ^= 0xFF
    blob_path.write_bytes(bytes(corrupted))
    r1 = ver.verify_vault(job)
    assert not r1.passed
    assert r1.issues[0].issue_type in {"HASH_MISMATCH", "DECOMPRESS_ERROR"}
    blob_path.write_bytes(original_bytes)

    # 2. Delete blob on disk -> MISSING_BLOB
    blob_path.unlink()
    r2 = ver.verify_vault(job)
    assert not r2.passed
    assert r2.issues[0].issue_type == "MISSING_BLOB"
    blob_path.write_bytes(original_bytes)

    # 3. Invalid JSON manifest -> CORRUPT_MANIFEST
    bad_mf = get_manifests_dir(vault) / "bad_snap.json"
    bad_mf.write_text("{corrupt json!!!", encoding="utf-8")
    r3 = ver.verify_vault(job)
    assert not r3.passed
    assert any(i.issue_type == "CORRUPT_MANIFEST" for i in r3.issues)


# ---------------------------------------------------------------------------
# 1.3 Debounced Watchdog Daemon & Concurrency Edge Cases
# ---------------------------------------------------------------------------
def test_daemon_debounce_suppression_pause_and_concurrent_locks(tmp_path: Path) -> None:
    src = tmp_path / "src_daemon"
    vault = tmp_path / "vault_daemon"
    src.mkdir()
    vault.mkdir()

    (src / "doc.txt").write_text("init", encoding="utf-8")
    job = BackupJob("daemon-1", "Daemon Test", str(src), str(vault), debounce_seconds=1)

    eng = SnapshotEngine()
    events: list[DaemonEvent] = []
    daemon = DebouncedBackupDaemon(snapshot_engine=eng, on_event=events.append)

    daemon.start([job])
    try:
        # 1. Excluded files only -> zero snapshots triggered
        pycache = src / "__pycache__"
        pycache.mkdir()
        (pycache / "x.pyc").write_bytes(b"\x00\x01\x02")
        (src / "scratch.tmp").write_text("temp", encoding="utf-8")
        time.sleep(1.5)
        assert len(eng.list_snapshots(str(vault))) == 0

        # 2. 5 rapid writes within 200ms -> exactly 1 coalesced WATCHER snapshot with final state
        for i in range(1, 6):
            (src / "doc.txt").write_text(f"final_state_{i}", encoding="utf-8")
            time.sleep(0.03)

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if len(eng.list_snapshots(str(vault))) >= 1:
                break
            time.sleep(0.1)
        time.sleep(1.2)

        snaps = eng.list_snapshots(str(vault))
        assert len(snaps) == 1
        assert snaps[0].trigger == "WATCHER"
        rst = RestoreEngine()
        out = tmp_path / "check_final.txt"
        rst.restore_single_file(str(vault), snaps[0], "doc.txt", str(out))
        assert out.read_text(encoding="utf-8") == "final_state_5"

        # 3. Pause -> modify file -> no automatic snapshot
        daemon.pause()
        assert daemon.state == DaemonState.PAUSED
        (src / "doc.txt").write_text("paused_edit", encoding="utf-8")
        time.sleep(1.5)
        assert len(eng.list_snapshots(str(vault))) == 1

        # 4. Resume + concurrent manual backups from two separate threads
        daemon.resume()
        assert daemon.state == DaemonState.RUNNING

        results: list[object] = []
        errors: list[Exception] = []

        def _worker() -> None:
            try:
                results.append(daemon.trigger_manual_backup(job, skip_if_unchanged=False))
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=10.0)
        t2.join(timeout=10.0)

        assert not errors
        assert len(results) == 2
        assert all(r is not None for r in results)

        # Verify all manifests & blobs are intact after concurrent triggers
        report = IntegrityVerifier().verify_vault(job)
        assert report.passed
    finally:
        daemon.stop()
        assert daemon.state == DaemonState.STOPPED
