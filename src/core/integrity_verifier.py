"""Cryptographic SHA-256 vault integrity scrub and corruption detector."""

from __future__ import annotations

import hashlib
import json
import lzma
import zlib
from datetime import datetime, timezone
from pathlib import Path

from src.core.snapshot_engine import (
    MAGIC_LZMA,
    MAGIC_ZLIB,
    get_blob_path,
    get_manifests_dir,
)
from src.models.backup_models import (
    BackupJob,
    IntegrityIssue,
    IntegrityReport,
    SnapshotManifest,
)


class IntegrityVerifier:
    """Scrubs all manifests and decompresses/hashes every referenced vault blob."""

    def verify_vault(self, job: BackupJob) -> IntegrityReport:
        """Verify every manifest and unique blob in job.vault_dir against SHA-256 digests."""
        checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        manifests_root = get_manifests_dir(job.vault_dir)

        issues: list[IntegrityIssue] = []
        valid_manifests: list[SnapshotManifest] = []
        snapshots_checked = 0

        if manifests_root.exists():
            for mf_path in sorted(manifests_root.glob("*.json")):
                snapshots_checked += 1
                try:
                    raw_text = mf_path.read_text(encoding="utf-8")
                    data = json.loads(raw_text)
                    manifest = SnapshotManifest.from_dict(data)
                    valid_manifests.append(manifest)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    issues.append(
                        IntegrityIssue(
                            snapshot_id=mf_path.stem,
                            relative_path=mf_path.name,
                            sha256="",
                            issue_type="CORRUPT_MANIFEST",
                            details=f"Failed to parse snapshot manifest: {exc}",
                        )
                    )

        # Cache verification outcome per unique SHA-256 so each blob is decompressed once
        # Value is None if verified OK, or (issue_type, details) tuple on failure
        blob_results: dict[str, tuple[str, str] | None] = {}
        blobs_verified = 0

        for manifest in valid_manifests:
            for entry in manifest.files:
                sha = entry.sha256
                if sha not in blob_results:
                    outcome = self._verify_single_blob(job.vault_dir, sha)
                    blob_results[sha] = outcome
                    if outcome is None:
                        blobs_verified += 1

                failure = blob_results[sha]
                if failure is not None:
                    issue_type, details = failure
                    issues.append(
                        IntegrityIssue(
                            snapshot_id=manifest.snapshot_id,
                            relative_path=entry.relative_path,
                            sha256=sha,
                            issue_type=issue_type,
                            details=details,
                        )
                    )

        return IntegrityReport(
            job_id=job.job_id,
            checked_at=checked_at,
            snapshots_checked=snapshots_checked,
            blobs_verified=blobs_verified,
            issues=issues,
        )

    @staticmethod
    def _verify_single_blob(vault_dir: str, expected_sha256: str) -> tuple[str, str] | None:
        """Decompress and hash one blob. Returns None if valid, else (issue_type, details)."""
        blob_path = get_blob_path(vault_dir, expected_sha256)
        if not blob_path.exists():
            return ("MISSING_BLOB", f"Expected blob file not found: {blob_path}")

        try:
            payload = blob_path.read_bytes()
        except OSError as exc:
            return ("DECOMPRESS_ERROR", f"Unable to read blob file: {exc}")

        if len(payload) < 4:
            return ("DECOMPRESS_ERROR", "Blob payload is truncated (< 4 bytes)")

        header = payload[:4]
        body = payload[4:]
        try:
            if header == MAGIC_ZLIB:
                raw_bytes = zlib.decompress(body)
            elif header == MAGIC_LZMA:
                raw_bytes = lzma.decompress(body)
            else:
                return ("DECOMPRESS_ERROR", f"Unrecognized blob codec header: {header!r}")
        except (zlib.error, lzma.LZMAError) as exc:
            return ("DECOMPRESS_ERROR", f"Corrupt compressed stream: {exc}")

        actual_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        if actual_sha256 != expected_sha256:
            return (
                "HASH_MISMATCH",
                f"Expected SHA-256 {expected_sha256[:16]}..., got {actual_sha256[:16]}...",
            )

        return None
