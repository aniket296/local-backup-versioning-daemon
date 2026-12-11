"""SHA-256 differential snapshot engine and content-addressed compressed blob vault."""

from __future__ import annotations

import hashlib
import json
import lzma
import os
import tempfile
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from src.models.backup_models import (
    BackupJob,
    CompressionMode,
    FileEntry,
    SnapshotManifest,
)
from src.utils.pattern_matcher import normalize_rel_path, should_exclude


MAGIC_ZLIB = b"ZLB1"
MAGIC_LZMA = b"LZM1"
BLOBS_DIRNAME = "blobs"
MANIFESTS_DIRNAME = "manifests"


def get_blob_path(vault_dir: str | Path, sha256_hex: str) -> Path:
    """Return the content-addressed path for a SHA-256 blob inside vault_dir."""
    return Path(vault_dir) / BLOBS_DIRNAME / sha256_hex[:2] / f"{sha256_hex}.blob"


def get_manifests_dir(vault_dir: str | Path) -> Path:
    """Return the manifests directory path inside vault_dir."""
    return Path(vault_dir) / MANIFESTS_DIRNAME


def get_blobs_dir(vault_dir: str | Path) -> Path:
    """Return the blobs root directory path inside vault_dir."""
    return Path(vault_dir) / BLOBS_DIRNAME


def compress_payload(raw_bytes: bytes, mode: CompressionMode) -> bytes:
    """Compress raw file bytes and prefix with the 4-byte codec magic header."""
    if mode == CompressionMode.LZMA:
        return MAGIC_LZMA + lzma.compress(raw_bytes)
    return MAGIC_ZLIB + zlib.compress(raw_bytes, level=6)


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    """Atomically write bytes to target using a same-directory temporary file and os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".part", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _is_subpath(child: Path, parent: Path) -> bool:
    """Return True if child is equal to or nested inside parent."""
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


class SnapshotEngine:
    """Creates, lists, and analyzes content-addressed differential snapshots."""

    def create_snapshot(
        self,
        job: BackupJob,
        trigger: str = "MANUAL",
        skip_if_unchanged: bool = False,
    ) -> Optional[SnapshotManifest]:
        """Scan job.source_dir and create a differential SnapshotManifest in job.vault_dir.

        If ``skip_if_unchanged=True`` and the complete set of relative paths and SHA-256
        digests matches the most recent snapshot identically, returns ``None`` without
        creating a redundant manifest.
        """
        source_root = Path(job.source_dir).resolve()
        if not source_root.exists() or not source_root.is_dir():
            raise FileNotFoundError(f"Source directory does not exist: {job.source_dir}")

        vault_root = Path(job.vault_dir).resolve()
        blobs_root = get_blobs_dir(vault_root)
        manifests_root = get_manifests_dir(vault_root)
        blobs_root.mkdir(parents=True, exist_ok=True)
        manifests_root.mkdir(parents=True, exist_ok=True)

        vault_inside_source = _is_subpath(vault_root, source_root)

        previous_snapshots = self.list_snapshots(str(vault_root))
        latest_snapshot = previous_snapshots[0] if previous_snapshots else None
        latest_index: dict[str, str] = (
            {entry.relative_path: entry.sha256 for entry in latest_snapshot.files}
            if latest_snapshot is not None
            else {}
        )

        # Phase 1: Scan source files and compute SHA-256 digests
        scanned: list[tuple[str, Path, str, int, float]] = []
        for dirpath, dirnames, filenames in os.walk(source_root):
            current_dir = Path(dirpath)

            # Prune vault directory (if nested inside source) and excluded directories in-place
            kept_dirs: list[str] = []
            for dname in sorted(dirnames):
                candidate_dir = current_dir / dname
                if vault_inside_source and _is_subpath(candidate_dir, vault_root):
                    continue
                rel_dir = normalize_rel_path(str(candidate_dir.relative_to(source_root)))
                if should_exclude(rel_dir, job.exclude_patterns):
                    continue
                kept_dirs.append(dname)
            dirnames[:] = kept_dirs

            for fname in sorted(filenames):
                file_path = current_dir / fname
                if vault_inside_source and _is_subpath(file_path, vault_root):
                    continue
                if file_path.is_symlink():
                    continue
                rel_path = normalize_rel_path(str(file_path.relative_to(source_root)))
                if should_exclude(rel_path, job.exclude_patterns):
                    continue

                try:
                    stat_info = file_path.stat()
                    sha256_hex = self._hash_file(file_path)
                except OSError:
                    # Skip transient locked/disappeared files gracefully
                    continue

                scanned.append(
                    (rel_path, file_path, sha256_hex, stat_info.st_size, stat_info.st_mtime)
                )

        current_index = {rel_path: sha for rel_path, _, sha, _, _ in scanned}
        if skip_if_unchanged and latest_snapshot is not None and current_index == latest_index:
            return None

        # Phase 2: Store new blobs (content-addressed deduplication) and build FileEntry list
        entries: list[FileEntry] = []
        changed_files = 0
        deduplicated_files = 0
        logical_bytes = 0
        stored_new_bytes = 0

        for rel_path, file_path, sha256_hex, size_bytes, mtime in scanned:
            logical_bytes += size_bytes
            blob_path = get_blob_path(vault_root, sha256_hex)

            if blob_path.exists():
                compressed_bytes = blob_path.stat().st_size
                blob_codec = self._detect_blob_codec(blob_path, fallback=job.compression)
                deduplicated_files += 1
            else:
                raw_bytes = file_path.read_bytes()
                # Recompute digest on exact read bytes to guard against mid-scan edits
                actual_sha = hashlib.sha256(raw_bytes).hexdigest()
                sha256_hex = actual_sha
                size_bytes = len(raw_bytes)
                blob_path = get_blob_path(vault_root, sha256_hex)

                if blob_path.exists():
                    compressed_bytes = blob_path.stat().st_size
                    blob_codec = self._detect_blob_codec(blob_path, fallback=job.compression)
                    deduplicated_files += 1
                else:
                    payload = compress_payload(raw_bytes, job.compression)
                    _atomic_write_bytes(blob_path, payload)
                    compressed_bytes = len(payload)
                    blob_codec = job.compression
                    changed_files += 1
                    stored_new_bytes += compressed_bytes

            entries.append(
                FileEntry(
                    relative_path=rel_path,
                    sha256=sha256_hex,
                    size_bytes=size_bytes,
                    compressed_bytes=compressed_bytes,
                    mtime=mtime,
                    compression=blob_codec,
                )
            )

        now_utc = datetime.now(timezone.utc)
        created_at = now_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        short_uid = uuid.uuid4().hex[:6]
        snapshot_id = f"snap_{now_utc.strftime('%Y%m%d_%H%M%S')}_{short_uid}"

        manifest = SnapshotManifest(
            snapshot_id=snapshot_id,
            job_id=job.job_id,
            job_name=job.name,
            created_at=created_at,
            trigger=trigger.upper(),
            compression=job.compression,
            total_files=len(entries),
            changed_files=changed_files,
            deduplicated_files=deduplicated_files,
            logical_bytes=logical_bytes,
            stored_new_bytes=stored_new_bytes,
            files=entries,
        )

        manifest_path = manifests_root / f"{snapshot_id}.json"
        manifest_bytes = json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False).encode("utf-8")
        _atomic_write_bytes(manifest_path, manifest_bytes)
        job.last_snapshot_at = created_at
        return manifest

    def list_snapshots(self, vault_dir: str) -> list[SnapshotManifest]:
        """Load and return all valid SnapshotManifests in vault_dir sorted newest-first."""
        manifests_root = get_manifests_dir(vault_dir)
        if not manifests_root.exists():
            return []

        manifests: list[SnapshotManifest] = []
        for path in manifests_root.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                manifests.append(SnapshotManifest.from_dict(data))
            except (OSError, ValueError, KeyError, TypeError):
                continue

        manifests.sort(key=lambda m: (m.created_at, m.snapshot_id), reverse=True)
        return manifests

    def get_vault_stats(self, vault_dir: str) -> dict[str, int | float]:
        """Compute snapshot counts, unique blob counts, physical/logical bytes, and space saved."""
        manifests = self.list_snapshots(vault_dir)
        logical_bytes = sum(m.logical_bytes for m in manifests)

        blobs_root = get_blobs_dir(vault_dir)
        unique_blobs = 0
        physical_blob_bytes = 0
        if blobs_root.exists():
            for blob_file in blobs_root.rglob("*.blob"):
                if blob_file.is_file():
                    unique_blobs += 1
                    try:
                        physical_blob_bytes += blob_file.stat().st_size
                    except OSError:
                        pass

        manifests_root = get_manifests_dir(vault_dir)
        manifest_bytes = 0
        if manifests_root.exists():
            for mf in manifests_root.glob("*.json"):
                try:
                    manifest_bytes += mf.stat().st_size
                except OSError:
                    pass

        physical_bytes = physical_blob_bytes + manifest_bytes
        if logical_bytes > 0:
            saved_bytes = max(0, logical_bytes - physical_bytes)
            space_saved_pct = round((saved_bytes / logical_bytes) * 100.0, 1)
        else:
            saved_bytes = 0
            space_saved_pct = 0.0

        return {
            "total_snapshots": len(manifests),
            "total_unique_blobs": unique_blobs,
            "physical_bytes": physical_bytes,
            "logical_bytes": logical_bytes,
            "space_saved_bytes": saved_bytes,
            "space_saved_pct": space_saved_pct,
        }

    @staticmethod
    def _hash_file(file_path: Path, chunk_size: int = 65536) -> str:
        digest = hashlib.sha256()
        with file_path.open("rb") as handle:
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _detect_blob_codec(blob_path: Path, fallback: CompressionMode) -> CompressionMode:
        try:
            with blob_path.open("rb") as handle:
                header = handle.read(4)
            if header == MAGIC_LZMA:
                return CompressionMode.LZMA
            if header == MAGIC_ZLIB:
                return CompressionMode.ZLIB
        except OSError:
            pass
        return fallback
