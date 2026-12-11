"""Rolling snapshot retention enforcement and mark-and-sweep blob garbage collection."""

from __future__ import annotations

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
        manifests = self._engine.list_snapshots(vault_dir)
        if not manifests:
            reclaimed_blobs, reclaimed_bytes = self._sweep_unreferenced_blobs(vault_dir, [])
            return 0, reclaimed_blobs, reclaimed_bytes

        pruned_manifests = 0
        reclaimed_blobs = 0
        reclaimed_bytes = 0

        min_keep = 1 if job.max_snapshots >= 1 else 0
        max_keep = max(min_keep, job.max_snapshots)

        # Phase 1: Prune oldest manifests beyond max_snapshots
        if len(manifests) > max_keep:
            to_prune = manifests[max_keep:]
            manifests = manifests[:max_keep]
            for expired in to_prune:
                reclaimed_bytes += self._delete_manifest_file(vault_dir, expired.snapshot_id)
                pruned_manifests += 1

        # Sweep unreferenced blobs after count-based pruning
        blobs_del, bytes_del = self._sweep_unreferenced_blobs(vault_dir, manifests)
        reclaimed_blobs += blobs_del
        reclaimed_bytes += bytes_del

        # Phase 2: Enforce max_vault_mb budget by pruning oldest remaining manifests
        max_vault_bytes = int(job.max_vault_mb * 1024 * 1024)
        if max_vault_bytes > 0:
            while len(manifests) > min_keep:
                current_size = self._compute_vault_physical_bytes(vault_dir)
                if current_size <= max_vault_bytes:
                    break
                oldest = manifests.pop()
                reclaimed_bytes += self._delete_manifest_file(vault_dir, oldest.snapshot_id)
                pruned_manifests += 1

                blobs_del, bytes_del = self._sweep_unreferenced_blobs(vault_dir, manifests)
                reclaimed_blobs += blobs_del
                reclaimed_bytes += bytes_del

        return pruned_manifests, reclaimed_blobs, reclaimed_bytes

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
    ) -> tuple[int, int]:
        """Mark all SHA-256 hashes referenced by surviving manifests and sweep dead blobs."""
        live_hashes: set[str] = set()
        for manifest in surviving_manifests:
            for entry in manifest.files:
                live_hashes.add(entry.sha256)

        blobs_root = get_blobs_dir(vault_dir)
        if not blobs_root.exists():
            return 0, 0

        reclaimed_blobs = 0
        reclaimed_bytes = 0

        for blob_file in list(blobs_root.rglob("*.blob")):
            if not blob_file.is_file():
                continue
            blob_hash = blob_file.stem
            if blob_hash not in live_hashes:
                try:
                    size = blob_file.stat().st_size
                    blob_file.unlink()
                    reclaimed_blobs += 1
                    reclaimed_bytes += size
                except OSError:
                    continue

        # Remove now-empty shard subdirectories
        for shard_dir in list(blobs_root.iterdir()):
            if shard_dir.is_dir():
                try:
                    if not any(shard_dir.iterdir()):
                        shard_dir.rmdir()
                except OSError:
                    pass

        return reclaimed_blobs, reclaimed_bytes

    @staticmethod
    def _compute_vault_physical_bytes(vault_dir: str) -> int:
        total = 0
        vault_root = Path(vault_dir)
        if not vault_root.exists():
            return 0
        for path in vault_root.rglob("*"):
            if path.is_file():
                try:
                    total += path.stat().st_size
                except OSError:
                    pass
        return total
