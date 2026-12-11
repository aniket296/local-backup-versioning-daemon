"""Application settings and atomic persistent BackupJob registry."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from src.models.backup_models import BackupJob, CompressionMode


@dataclass(frozen=True)
class AppSettings:
    """Environment-driven application defaults."""

    log_level: str = "INFO"
    default_debounce_seconds: int = 5
    default_max_snapshots: int = 25
    default_max_vault_mb: int = 2048
    default_compression_mode: CompressionMode = CompressionMode.ZLIB
    minimize_to_tray: bool = True


def load_app_settings(env_file: Optional[Path] = None) -> AppSettings:
    """Load environment configuration from .env (if present) and OS environment."""
    if env_file is not None:
        load_dotenv(dotenv_path=env_file, override=False)
    else:
        load_dotenv(override=False)

    log_level = os.getenv("APP_LOG_LEVEL", "INFO").strip().upper() or "INFO"

    def _int_env(name: str, default: int, minimum: int = 1) -> int:
        raw = os.getenv(name, str(default)).strip()
        try:
            return max(minimum, int(raw))
        except ValueError:
            return default

    raw_comp = os.getenv("DEFAULT_COMPRESSION_MODE", "zlib").strip().lower()
    try:
        comp_mode = CompressionMode(raw_comp)
    except ValueError:
        comp_mode = CompressionMode.ZLIB

    raw_tray = os.getenv("MINIMIZE_TO_TRAY", "true").strip().lower()
    minimize_to_tray = raw_tray in {"1", "true", "yes", "on"}

    return AppSettings(
        log_level=log_level,
        default_debounce_seconds=_int_env("DEFAULT_DEBOUNCE_SECONDS", 5, minimum=1),
        default_max_snapshots=_int_env("DEFAULT_MAX_SNAPSHOTS", 25, minimum=1),
        default_max_vault_mb=_int_env("DEFAULT_MAX_VAULT_MB", 2048, minimum=1),
        default_compression_mode=comp_mode,
        minimize_to_tray=minimize_to_tray,
    )


def get_app_state_dir(custom_dir: Optional[Path] = None) -> Path:
    """Return and ensure the local state directory (~/.local_backup_daemon)."""
    state_dir = custom_dir if custom_dir is not None else (Path.home() / ".local_backup_daemon")
    state_dir.mkdir(parents=True, exist_ok=True)
    return state_dir


def get_jobs_file_path(state_dir: Optional[Path] = None) -> Path:
    """Return path to the persistent jobs.json registry file."""
    return get_app_state_dir(state_dir) / "jobs.json"


def get_log_file_path(state_dir: Optional[Path] = None) -> Path:
    """Return path to the rotating application log file."""
    return get_app_state_dir(state_dir) / "app.log"


def save_jobs(jobs: list[BackupJob], state_dir: Optional[Path] = None) -> Path:
    """Atomically persist all BackupJob configurations to jobs.json."""
    target = get_jobs_file_path(state_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "jobs": [job.to_dict() for job in jobs],
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)

    fd, tmp_name = tempfile.mkstemp(prefix="jobs_", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target


def load_jobs(state_dir: Optional[Path] = None) -> list[BackupJob]:
    """Load BackupJob configurations from jobs.json with safe fallback on missing/corrupt files."""
    target = get_jobs_file_path(state_dir)
    if not target.exists():
        return []
    try:
        raw_text = target.read_text(encoding="utf-8")
        data = json.loads(raw_text)
        raw_jobs = data.get("jobs", []) if isinstance(data, dict) else []
        loaded: list[BackupJob] = []
        for item in raw_jobs:
            if isinstance(item, dict):
                loaded.append(BackupJob.from_dict(item))
        return loaded
    except (OSError, ValueError, KeyError, TypeError):
        return []
