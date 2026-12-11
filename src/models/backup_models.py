"""Strongly-typed domain models for Automated Local Backup & Versioning Daemon."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


DEFAULT_EXCLUDE_PATTERNS: list[str] = [
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "*.tmp",
    "*.log",
    "Thumbs.db",
]


def _default_excludes() -> list[str]:
    return list(DEFAULT_EXCLUDE_PATTERNS)


class CompressionMode(Enum):
    """Supported lossless blob compression codecs."""

    ZLIB = "zlib"
    LZMA = "lzma"


class DaemonState(Enum):
    """Lifecycle states of the background filesystem watcher daemon."""

    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"


@dataclass
class BackupJob:
    """Configuration and status metadata for a watched directory backup job."""

    job_id: str
    name: str
    source_dir: str
    vault_dir: str
    exclude_patterns: list[str] = field(default_factory=_default_excludes)
    debounce_seconds: int = 5
    interval_minutes: int = 0
    max_snapshots: int = 25
    max_vault_mb: int = 2048
    compression: CompressionMode = CompressionMode.ZLIB
    enabled: bool = True
    last_snapshot_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "name": self.name,
            "source_dir": self.source_dir,
            "vault_dir": self.vault_dir,
            "exclude_patterns": list(self.exclude_patterns),
            "debounce_seconds": int(self.debounce_seconds),
            "interval_minutes": int(self.interval_minutes),
            "max_snapshots": int(self.max_snapshots),
            "max_vault_mb": int(self.max_vault_mb),
            "compression": self.compression.value,
            "enabled": bool(self.enabled),
            "last_snapshot_at": self.last_snapshot_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BackupJob:
        raw_comp = data.get("compression", CompressionMode.ZLIB.value)
        compression = (
            raw_comp
            if isinstance(raw_comp, CompressionMode)
            else CompressionMode(str(raw_comp).lower())
        )
        raw_excludes = data.get("exclude_patterns")
        excludes = list(raw_excludes) if raw_excludes is not None else _default_excludes()
        return cls(
            job_id=str(data["job_id"]),
            name=str(data["name"]),
            source_dir=str(data["source_dir"]),
            vault_dir=str(data["vault_dir"]),
            exclude_patterns=excludes,
            debounce_seconds=int(data.get("debounce_seconds", 5)),
            interval_minutes=int(data.get("interval_minutes", 0)),
            max_snapshots=int(data.get("max_snapshots", 25)),
            max_vault_mb=int(data.get("max_vault_mb", 2048)),
            compression=compression,
            enabled=bool(data.get("enabled", True)),
            last_snapshot_at=data.get("last_snapshot_at"),
        )


@dataclass
class FileEntry:
    """Metadata record for a single file captured in a point-in-time snapshot."""

    relative_path: str
    sha256: str
    size_bytes: int
    compressed_bytes: int
    mtime: float
    compression: CompressionMode

    def to_dict(self) -> dict[str, Any]:
        return {
            "relative_path": self.relative_path,
            "sha256": self.sha256,
            "size_bytes": int(self.size_bytes),
            "compressed_bytes": int(self.compressed_bytes),
            "mtime": float(self.mtime),
            "compression": self.compression.value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FileEntry:
        raw_comp = data.get("compression", "zlib")
        if raw_comp == "zlib":
            compression = CompressionMode.ZLIB
        elif raw_comp == "lzma":
            compression = CompressionMode.LZMA
        elif isinstance(raw_comp, CompressionMode):
            compression = raw_comp
        else:
            compression = CompressionMode(str(raw_comp).lower())
        rel = data["relative_path"]
        if "\\" in rel:
            rel = rel.replace("\\", "/")
        return cls(
            relative_path=rel,
            sha256=data["sha256"],
            size_bytes=int(data["size_bytes"]),
            compressed_bytes=int(data["compressed_bytes"]),
            mtime=float(data["mtime"]),
            compression=compression,
        )


@dataclass
class SnapshotManifest:
    """Point-in-time snapshot record referencing content-addressed compressed blobs."""

    snapshot_id: str
    job_id: str
    job_name: str
    created_at: str
    trigger: str
    compression: CompressionMode
    total_files: int
    changed_files: int
    deduplicated_files: int
    logical_bytes: int
    stored_new_bytes: int
    files: list[FileEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "job_id": self.job_id,
            "job_name": self.job_name,
            "created_at": self.created_at,
            "trigger": self.trigger,
            "compression": self.compression.value,
            "total_files": int(self.total_files),
            "changed_files": int(self.changed_files),
            "deduplicated_files": int(self.deduplicated_files),
            "logical_bytes": int(self.logical_bytes),
            "stored_new_bytes": int(self.stored_new_bytes),
            "files": [entry.to_dict() for entry in self.files],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SnapshotManifest:
        raw_comp = data.get("compression", CompressionMode.ZLIB.value)
        compression = (
            raw_comp
            if isinstance(raw_comp, CompressionMode)
            else CompressionMode(str(raw_comp).lower())
        )
        entries = [FileEntry.from_dict(item) for item in data.get("files", [])]
        return cls(
            snapshot_id=str(data["snapshot_id"]),
            job_id=str(data["job_id"]),
            job_name=str(data["job_name"]),
            created_at=str(data["created_at"]),
            trigger=str(data["trigger"]),
            compression=compression,
            total_files=int(data["total_files"]),
            changed_files=int(data["changed_files"]),
            deduplicated_files=int(data["deduplicated_files"]),
            logical_bytes=int(data["logical_bytes"]),
            stored_new_bytes=int(data["stored_new_bytes"]),
            files=entries,
        )


@dataclass
class IntegrityIssue:
    """Single detected integrity anomaly during a cryptographic vault scrub."""

    snapshot_id: str
    relative_path: str
    sha256: str
    issue_type: str
    details: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "relative_path": self.relative_path,
            "sha256": self.sha256,
            "issue_type": self.issue_type,
            "details": self.details,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IntegrityIssue:
        return cls(
            snapshot_id=str(data["snapshot_id"]),
            relative_path=str(data["relative_path"]),
            sha256=str(data["sha256"]),
            issue_type=str(data["issue_type"]),
            details=str(data["details"]),
        )


@dataclass
class IntegrityReport:
    """Aggregate result of a cryptographic SHA-256 vault integrity scrub."""

    job_id: str
    checked_at: str
    snapshots_checked: int
    blobs_verified: int
    issues: list[IntegrityIssue] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.issues) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "checked_at": self.checked_at,
            "snapshots_checked": int(self.snapshots_checked),
            "blobs_verified": int(self.blobs_verified),
            "passed": self.passed,
            "issues": [issue.to_dict() for issue in self.issues],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IntegrityReport:
        issues = [IntegrityIssue.from_dict(item) for item in data.get("issues", [])]
        return cls(
            job_id=str(data["job_id"]),
            checked_at=str(data["checked_at"]),
            snapshots_checked=int(data["snapshots_checked"]),
            blobs_verified=int(data["blobs_verified"]),
            issues=issues,
        )


@dataclass
class DaemonEvent:
    """Structured audit/status event emitted by the background backup daemon."""

    timestamp: str
    level: str
    job_name: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "level": self.level,
            "job_name": self.job_name,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DaemonEvent:
        return cls(
            timestamp=str(data["timestamp"]),
            level=str(data["level"]),
            job_name=str(data["job_name"]),
            message=str(data["message"]),
        )
