"""Point-in-time single-file/full-snapshot restore and unified text version diff engine."""

from __future__ import annotations

import difflib
import hashlib
import lzma
import os
import zlib
from pathlib import Path

from src.core.snapshot_engine import MAGIC_LZMA, MAGIC_ZLIB, get_blob_path
from src.models.backup_models import FileEntry, SnapshotManifest
from src.utils.pattern_matcher import normalize_rel_path


def read_blob_bytes(vault_dir: str, sha256: str) -> bytes:
    """Read, decompress, and cryptographically verify a content-addressed vault blob.

    Raises:
        FileNotFoundError: If the blob file does not exist in the vault.
        ValueError: If the magic header is unknown, decompression fails, or SHA-256 mismatches.
    """
    blob_path = get_blob_path(vault_dir, sha256)
    if not blob_path.exists():
        raise FileNotFoundError(f"Missing blob for SHA-256 {sha256}: {blob_path}")

    payload = blob_path.read_bytes()
    if len(payload) < 4:
        raise ValueError(f"Corrupt blob (too short) for SHA-256 {sha256}")

    header = payload[:4]
    compressed_body = payload[4:]

    try:
        if header == MAGIC_ZLIB:
            raw_bytes = zlib.decompress(compressed_body)
        elif header == MAGIC_LZMA:
            raw_bytes = lzma.decompress(compressed_body)
        else:
            raise ValueError(f"Unknown blob codec header {header!r} for SHA-256 {sha256}")
    except (zlib.error, lzma.LZMAError) as exc:
        raise ValueError(f"Decompression failed for SHA-256 {sha256}: {exc}") from exc

    actual_digest = hashlib.sha256(raw_bytes).hexdigest()
    if actual_digest != sha256:
        raise ValueError(
            f"SHA-256 hash mismatch for blob: expected {sha256}, got {actual_digest}"
        )

    return raw_bytes


def _is_likely_binary(data: bytes) -> bool:
    """Heuristic check for binary payloads (NUL bytes or invalid UTF-8)."""
    if b"\x00" in data[:8192]:
        return True
    try:
        data.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True


class RestoreEngine:
    """Restores individual files or entire snapshots and computes unified text diffs."""

    def restore_single_file(
        self,
        vault_dir: str,
        manifest: SnapshotManifest,
        relative_path: str,
        destination_path: str,
    ) -> str:
        """Restore a single file from a historical snapshot to destination_path."""
        norm_rel = normalize_rel_path(relative_path)
        entry = self._find_entry(manifest, norm_rel)
        if entry is None:
            raise KeyError(
                f"File '{norm_rel}' not found in snapshot '{manifest.snapshot_id}'"
            )

        raw_bytes = read_blob_bytes(vault_dir, entry.sha256)
        dest = Path(destination_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw_bytes)

        try:
            os.utime(dest, (entry.mtime, entry.mtime))
        except OSError:
            pass

        return str(dest.resolve())

    def restore_full_snapshot(
        self,
        vault_dir: str,
        manifest: SnapshotManifest,
        destination_dir: str,
    ) -> int:
        """Reconstruct every file in a snapshot into destination_dir."""
        dest_root = Path(destination_dir).resolve()
        dest_root.mkdir(parents=True, exist_ok=True)

        restored_count = 0
        for entry in manifest.files:
            norm_rel = normalize_rel_path(entry.relative_path)
            target_path = (dest_root / norm_rel).resolve()

            # Guard against path traversal in tampered manifests
            try:
                target_path.relative_to(dest_root)
            except ValueError as exc:
                raise ValueError(
                    f"Unsafe relative path in manifest: {entry.relative_path}"
                ) from exc

            raw_bytes = read_blob_bytes(vault_dir, entry.sha256)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(raw_bytes)
            try:
                os.utime(target_path, (entry.mtime, entry.mtime))
            except OSError:
                pass
            restored_count += 1

        return restored_count

    def diff_file_versions(
        self,
        vault_dir: str,
        older_manifest: SnapshotManifest,
        newer_manifest: SnapshotManifest,
        relative_path: str,
    ) -> str:
        """Generate a unified line diff between two snapshot versions of relative_path."""
        norm_rel = normalize_rel_path(relative_path)
        old_entry = self._find_entry(older_manifest, norm_rel)
        new_entry = self._find_entry(newer_manifest, norm_rel)

        if old_entry is None and new_entry is None:
            return f"File '{norm_rel}' does not exist in either selected snapshot."

        old_bytes = read_blob_bytes(vault_dir, old_entry.sha256) if old_entry else b""
        new_bytes = read_blob_bytes(vault_dir, new_entry.sha256) if new_entry else b""

        if (old_entry and _is_likely_binary(old_bytes)) or (
            new_entry and _is_likely_binary(new_bytes)
        ):
            old_desc = f"{old_entry.size_bytes} bytes ({old_entry.sha256[:12]})" if old_entry else "absent"
            new_desc = f"{new_entry.size_bytes} bytes ({new_entry.sha256[:12]})" if new_entry else "absent"
            return (
                f"[Binary file — text diff unavailable]\n"
                f"File: {norm_rel}\n"
                f"Older ({older_manifest.snapshot_id}): {old_desc}\n"
                f"Newer ({newer_manifest.snapshot_id}): {new_desc}"
            )

        if old_entry and new_entry and old_entry.sha256 == new_entry.sha256:
            return f"No differences: '{norm_rel}' is identical in both snapshots ({old_entry.sha256[:12]})."

        old_lines = old_bytes.decode("utf-8").splitlines(keepends=True)
        new_lines = new_bytes.decode("utf-8").splitlines(keepends=True)

        diff_lines = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"{norm_rel} ({older_manifest.snapshot_id})",
                tofile=f"{norm_rel} ({newer_manifest.snapshot_id})",
                lineterm="",
            )
        )
        if not diff_lines:
            return f"No text differences detected for '{norm_rel}'."
        return "\n".join(line.rstrip("\r\n") for line in diff_lines)

    @staticmethod
    def _find_entry(manifest: SnapshotManifest, norm_rel: str) -> FileEntry | None:
        for entry in manifest.files:
            if normalize_rel_path(entry.relative_path) == norm_rel:
                return entry
        return None
