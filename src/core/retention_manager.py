"""Rolling snapshot retention enforcement and mark-and-sweep blob garbage collection."""

from __future__ import annotations

import json
import os
from pathlib import Path

from src.core.snapshot_engine import (
    SnapshotEngine,
    get_blobs_dir,
    get_manifests_dir,
)
from src.models.backup_models import BackupJob, SnapshotManifest


class RetentionManager:
    """Enforces per-job snapshot count and vault size caps with safe mark-and-sweep GC."""

    def __init__(self, snapshot_engine: SnapshotEngine | None = None) -> None:
        self._engine = snapshot_engine or SnapshotEngine()

    def enforce_retention(self, job: BackupJob) -> tuple[int, int, int]:
        """Prune expired manifests and reclaim unreferenced blobs.

        Returns ``(pruned_manifests_count, reclaimed_blobs_count, reclaimed_bytes)``.
        Always preserves at least the single newest snapshot when ``max_snapshots >= 1``.
        """
        vault_dir = job.vault_dir
        manifests_root = get_manifests_dir(vault_dir)
        min_keep = 1 if job.max_snapshots >= 1 else 0
        max_keep = max(min_keep, job.max_snapshots)
        max_vault_bytes = int(job.max_vault_mb * 1024 * 1024)

        # Fast-path: count manifest files before parsing all JSON payloads
        manifest_file_count = 0
        if manifests_root.exists():
            with os.scandir(manifests_root) as it:
                for entry in it:
                    if entry.name.endswith(".json") and entry.is_file():
                        manifest_file_count += 1

        if manifest_file_count == 0:
            reclaimed_blobs, reclaimed_bytes, _ = self._sweep_unreferenced_blobs(vault_dir, [])
            return 0, reclaimed_blobs, reclaimed_bytes

        if manifest_file_count <= max_keep:
            if max_vault_bytes <= 0 or self._compute_vault_physical_bytes(vault_dir) <= max_vault_bytes:
                return 0, 0, 0

        manifest_records = self._load_manifest_index(vault_dir)
        if not manifest_records:
            reclaimed_blobs, reclaimed_bytes, _ = self._sweep_unreferenced_blobs_hashes(
                vault_dir, set()
            )
            return 0, reclaimed_blobs, reclaimed_bytes

        pruned_manifests = 0
        reclaimed_blobs = 0
        reclaimed_bytes = 0

        # Phase 1: Prune oldest manifests beyond max_snapshots
        vault_physical_bytes: int | None = None
        if len(manifest_records) > max_keep:
            to_prune = manifest_records[max_keep:]
            manifest_records = manifest_records[:max_keep]
            for expired_id, _, _ in to_prune:
                reclaimed_bytes += self._delete_manifest_file(vault_dir, expired_id)
                pruned_manifests += 1

            live_hashes = {h for _, _, hashes in manifest_records for h in hashes}
            blobs_del, bytes_del, surviving_blob_bytes = self._sweep_unreferenced_blobs_hashes(
                vault_dir, live_hashes
            )
            reclaimed_blobs += blobs_del
            reclaimed_bytes += bytes_del
            vault_physical_bytes = surviving_blob_bytes + self._compute_manifests_bytes(vault_dir)

        # Phase 2: Enforce max_vault_mb budget by pruning oldest remaining manifests
        if max_vault_bytes > 0:
            while len(manifest_records) > min_keep:
                current_size = (
                    vault_physical_bytes
                    if vault_physical_bytes is not None
                    else self._compute_vault_physical_bytes(vault_dir)
                )
                if current_size <= max_vault_bytes:
                    break
                oldest_id, _, _ = manifest_records.pop()
                reclaimed_bytes += self._delete_manifest_file(vault_dir, oldest_id)
                pruned_manifests += 1

                live_hashes = {h for _, _, hashes in manifest_records for h in hashes}
                blobs_del, bytes_del, surviving_blob_bytes = self._sweep_unreferenced_blobs_hashes(
                    vault_dir, live_hashes
                )
                reclaimed_blobs += blobs_del
                reclaimed_bytes += bytes_del
                vault_physical_bytes = surviving_blob_bytes + self._compute_manifests_bytes(
                    vault_dir
                )

        return pruned_manifests, reclaimed_blobs, reclaimed_bytes

    @staticmethod
    def _load_manifest_index(vault_dir: str) -> list[tuple[str, str, set[str]]]:
        """Load lightweight (snapshot_id, created_at, sha256_set) tuples sorted newest-first."""
        manifests_root = get_manifests_dir(vault_dir)
        if not manifests_root.exists():
            return []
        records: list[tuple[str, str, set[str]]] = []
        with os.scandir(manifests_root) as it:
            for entry in it:
                if not entry.name.endswith(".json") or not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    with open(entry.path, "r", encoding="utf-8") as fh:
                        data = json.load(fh)
                    snap_id = str(data["snapshot_id"])
                    created_at = str(data["created_at"])
                    hashes = {str(f["sha256"]) for f in data.get("files", [])}
                    records.append((snap_id, created_at, hashes))
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        records.sort(key=lambda r: (r[1], r[0]), reverse=True)
        return records

    @staticmethod
    def _delete_manifest_file(vault_dir: str, snapshot_id: str) -> int:
        manifest_path = get_manifests_dir(vault_dir) / f"{snapshot_id}.json"
        if not manifest_path.exists():
            return 0
        try:
            size = manifest_path.stat().st_size
            manifest_path.unlink()
            return size
        except OSError:
            return 0

    @staticmethod
    def _sweep_unreferenced_blobs(
        vault_dir: str,
        surviving_manifests: list[SnapshotManifest],
    ) -> tuple[int, int, int]:
        """Mark all SHA-256 hashes referenced by surviving manifests and sweep dead blobs."""
        live_hashes: set[str] = {
            entry.sha256 for manifest in surviving_manifests for entry in manifest.files
        }
        return RetentionManager._sweep_unreferenced_blobs_hashes(vault_dir, live_hashes)

    @staticmethod
    def _sweep_unreferenced_blobs_hashes(
        vault_dir: str,
        live_hashes: set[str],
    ) -> tuple[int, int, int]:
        """Sweep any blob file whose SHA-256 stem is not in live_hashes."""
        blobs_root = get_blobs_dir(vault_dir)
        if not blobs_root.exists():
            return 0, 0, 0

        reclaimed_blobs = 0
        reclaimed_bytes = 0
        surviving_blob_bytes = 0

        with os.scandir(blobs_root) as shard_it:
            for shard in shard_it:
                if not shard.is_dir():
                    continue
                shard_empty = True
                with os.scandir(shard.path) as blob_it:
                    for blob_entry in blob_it:
                        if not blob_entry.name.endswith(".blob"):
                            shard_empty = False
                            continue
                        blob_hash = blob_entry.name[:-5]
                        try:
                            size = blob_entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            shard_empty = False
                            continue
                        if blob_hash not in live_hashes:
                            try:
                                os.unlink(blob_entry.path)
                                reclaimed_blobs += 1
                                reclaimed_bytes += size
                            except OSError:
                                shard_empty = False
                                surviving_blob_bytes += size
                        else:
                            shard_empty = False
                            surviving_blob_bytes += size
                if shard_empty:
                    try:
                        os.rmdir(shard.path)
                    except OSError:
                        pass

        return reclaimed_blobs, reclaimed_bytes, surviving_blob_bytes

    @staticmethod
    def _compute_manifests_bytes(vault_dir: str) -> int:
        manifests_root = get_manifests_dir(vault_dir)
        if not manifests_root.exists():
            return 0
        total = 0
        with os.scandir(manifests_root) as it:
            for entry in it:
                if entry.is_file(follow_symlinks=False):
                    try:
                        total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        return total

    @staticmethod
    def _compute_vault_physical_bytes(vault_dir: str) -> int:
        total = RetentionManager._compute_manifests_bytes(vault_dir)
        blobs_root = get_blobs_dir(vault_dir)
        if not blobs_root.exists():
            return total
        with os.scandir(blobs_root) as shard_it:
            for shard in shard_it:
                if not shard.is_dir(follow_symlinks=False):
                    continue
                with os.scandir(shard.path) as blob_it:
                    for entry in blob_it:
                        if entry.is_file(follow_symlinks=False):
                            try:
                                total += entry.stat(follow_symlinks=False).st_size
                            except OSError:
                                pass
        return total
