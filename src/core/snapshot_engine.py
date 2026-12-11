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
    target_str = str(target)
    tmp_name = f"{target_str}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp_name, "wb") as handle:
            handle.write(data)
    except FileNotFoundError:
        os.makedirs(os.path.dirname(target_str), exist_ok=True)
        with open(tmp_name, "wb") as handle:
            handle.write(data)
    try:
        os.replace(tmp_name, target_str)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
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

        latest_snapshot = self._load_latest_snapshot(vault_root)
        latest_entries: dict[str, FileEntry] = (
            {entry.relative_path: entry for entry in latest_snapshot.files}
            if latest_snapshot is not None
            else {}
        )
        latest_index: dict[str, str] = {
            rel: entry.sha256 for rel, entry in latest_entries.items()
        }
        latest_blob_meta: dict[str, tuple[int, CompressionMode]] = {
            entry.sha256: (entry.compressed_bytes, entry.compression)
            for entry in latest_entries.values()
        }

        # Phase 1: Scan source files via os.scandir (zero extra stat/islink syscalls on Windows)
        scanned: list[tuple[str, str, str, int, float, Optional[bytes]]] = []
        source_root_str = str(source_root)
        vault_root_str = str(vault_root)
        vault_prefix = vault_root_str + os.sep
        now_ts = datetime.now(timezone.utc).timestamp()

        def _walk_scandir(dir_str: str, rel_prefix: str) -> None:
            try:
                dir_entries = sorted(os.scandir(dir_str), key=lambda e: e.name)
            except OSError:
                return

            for entry in dir_entries:
                entry_path = entry.path
                if vault_inside_source and (
                    entry_path == vault_root_str or entry_path.startswith(vault_prefix)
                ):
                    continue
                if entry.is_symlink():
                    continue

                rel_path = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
                if should_exclude(rel_path, job.exclude_patterns):
                    continue

                if entry.is_dir(follow_symlinks=False):
                    _walk_scandir(entry_path, rel_path)
                    continue

                if not entry.is_file(follow_symlinks=False):
                    continue

                try:
                    stat_info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue

                size_bytes = stat_info.st_size
                mtime = stat_info.st_mtime
                prev = latest_entries.get(rel_path)
                cached_raw: Optional[bytes] = None

                # Differential fast-path: reuse SHA-256 for settled unchanged files
                if (
                    prev is not None
                    and prev.size_bytes == size_bytes
                    and prev.mtime == mtime
                    and abs(now_ts - mtime) > 0.05
                ):
                    sha256_hex = prev.sha256
                elif size_bytes <= 2 * 1024 * 1024:
                    try:
                        with open(entry_path, "rb") as fh:
                            cached_raw = fh.read()
                        sha256_hex = hashlib.sha256(cached_raw).hexdigest()
                        size_bytes = len(cached_raw)
                    except OSError:
                        continue
                else:
                    try:
                        sha256_hex = self._hash_file_str(entry_path)
                    except OSError:
                        continue

                scanned.append((rel_path, entry_path, sha256_hex, size_bytes, mtime, cached_raw))

        _walk_scandir(source_root_str, "")

        current_index = {rel_path: sha for rel_path, _, sha, _, _, _ in scanned}
        if skip_if_unchanged and latest_snapshot is not None and current_index == latest_index:
            return None

        # Phase 2: Store new blobs (content-addressed deduplication) and build FileEntry list
        entries: list[FileEntry] = []
        changed_files = 0
        deduplicated_files = 0
        logical_bytes = 0
        stored_new_bytes = 0
        blobs_root_str = str(blobs_root)

        for rel_path, file_path_str, sha256_hex, size_bytes, mtime, cached_raw in scanned:
            logical_bytes += size_bytes
            blob_str = os.path.join(blobs_root_str, sha256_hex[:2], f"{sha256_hex}.blob")

            cached_meta = latest_blob_meta.get(sha256_hex)
            if cached_meta is not None:
                compressed_bytes, blob_codec = cached_meta
                deduplicated_files += 1
            elif os.path.exists(blob_str):
                compressed_bytes = os.path.getsize(blob_str)
                blob_codec = self._detect_blob_codec(Path(blob_str), fallback=job.compression)
                latest_blob_meta[sha256_hex] = (compressed_bytes, blob_codec)
                deduplicated_files += 1
            else:
                if cached_raw is not None:
                    raw_bytes = cached_raw
                else:
                    raw_bytes = Path(file_path_str).read_bytes()
                    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
                    size_bytes = len(raw_bytes)
                    blob_str = os.path.join(blobs_root_str, sha256_hex[:2], f"{sha256_hex}.blob")

                if os.path.exists(blob_str):
                    compressed_bytes = os.path.getsize(blob_str)
                    blob_codec = self._detect_blob_codec(Path(blob_str), fallback=job.compression)
                    latest_blob_meta[sha256_hex] = (compressed_bytes, blob_codec)
                    deduplicated_files += 1
                else:
                    payload = compress_payload(raw_bytes, job.compression)
                    _atomic_write_bytes(Path(blob_str), payload)
                    compressed_bytes = len(payload)
                    blob_codec = job.compression
                    latest_blob_meta[sha256_hex] = (compressed_bytes, blob_codec)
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
        manifest_bytes = json.dumps(
            manifest.to_dict(), separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        _atomic_write_bytes(manifest_path, manifest_bytes)
        job.last_snapshot_at = created_at
        return manifest

    def _load_latest_snapshot(self, vault_root: Path) -> Optional[SnapshotManifest]:
        """Load only the newest valid SnapshotManifest without parsing the entire history."""
        manifests_root = get_manifests_dir(vault_root)
        if not manifests_root.exists():
            return None

        candidates = sorted(
            manifests_root.glob("*.json"),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
        for path in candidates:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return SnapshotManifest.from_dict(data)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return None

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
    def _hash_file_str(file_path: str, chunk_size: int = 65536) -> str:
        digest = hashlib.sha256()
        with open(file_path, "rb") as handle:
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _hash_file(file_path: Path, chunk_size: int = 65536) -> str:
        return SnapshotEngine._hash_file_str(str(file_path), chunk_size=chunk_size)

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
