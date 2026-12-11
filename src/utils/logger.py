"""Rotating file logger and thread-safe queue handler for GUI audit updates."""

from __future__ import annotations

import logging
import queue
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from src.models.backup_models import DaemonEvent
from src.utils.config import get_log_file_path


class QueueLogHandler(logging.Handler):
    """Thread-safe logging handler that forwards log records into a queue as DaemonEvents."""

    def __init__(self, event_queue: queue.Queue[DaemonEvent]) -> None:
        super().__init__()
        self.event_queue = event_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level_map = {
                "DEBUG": "INFO",
                "INFO": "INFO",
                "WARNING": "WARN",
                "ERROR": "ERROR",
                "CRITICAL": "ERROR",
            }
            level = level_map.get(record.levelname, "INFO")
            job_name = getattr(record, "job_name", "System")
            event = DaemonEvent(
                timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                level=level,
                job_name=str(job_name),
                message=self.format(record),
            )
            self.event_queue.put_nowait(event)
        except Exception:
            self.handleError(record)


def setup_logger(
    name: str = "local_backup_daemon",
    level: str = "INFO",
    state_dir: Optional[Path] = None,
    event_queue: Optional[queue.Queue[DaemonEvent]] = None,
) -> logging.Logger:
    """Configure and return a logger with rotating file output and optional GUI queue sink."""
    logger = logging.getLogger(name)
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)
    logger.propagate = False

    log_path = get_log_file_path(state_dir)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Ensure only one RotatingFileHandler per resolved log file
    has_file_handler = any(
        isinstance(h, RotatingFileHandler) and Path(h.baseFilename).resolve() == log_path.resolve()
        for h in logger.handlers
    )
    if not has_file_handler:
        file_handler = RotatingFileHandler(
            filename=str(log_path),
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(numeric_level)
        logger.addHandler(file_handler)

    if event_queue is not None:
        has_queue_handler = any(
            isinstance(h, QueueLogHandler) and h.event_queue is event_queue
            for h in logger.handlers
        )
        if not has_queue_handler:
            q_handler = QueueLogHandler(event_queue)
            q_handler.setFormatter(logging.Formatter("%(message)s"))
            q_handler.setLevel(numeric_level)
            logger.addHandler(q_handler)

    return logger
