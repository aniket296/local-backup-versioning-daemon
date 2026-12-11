"""Gitignore-style exclusion pattern matching for backup scans and filesystem watchers."""

from __future__ import annotations

import fnmatch
from functools import lru_cache
from typing import Iterable


DEFAULT_EXCLUSION_PRESETS: dict[str, list[str]] = {
    "Python / Node Dev": [
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        "dist",
        "build",
        "*.pyc",
        "*.tmp",
        "*.log",
        "Thumbs.db",
        ".DS_Store",
    ],
    "Documents Only": [
        "~$*",
        "*.tmp",
        "*.bak",
        "*.crdownload",
        "Thumbs.db",
        "Desktop.ini",
        ".DS_Store",
    ],
    "Minimal": [
        "*.tmp",
        "Thumbs.db",
        ".DS_Store",
    ],
}


def normalize_rel_path(relative_path: str) -> str:
    """Normalize a relative path to clean POSIX forward-slash format."""
    norm = relative_path.replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


@lru_cache(maxsize=256)
def _prepare_patterns(patterns_tuple: tuple[str, ...]) -> tuple[tuple[str, bool], ...]:
    """Pre-normalize and classify patterns into (pattern_lower, has_slash) pairs."""
    prepared: list[tuple[str, bool]] = []
    for raw_pattern in patterns_tuple:
        pattern = raw_pattern.strip()
        if not pattern or pattern.startswith("#"):
            continue
        norm_pat = normalize_rel_path(pattern).rstrip("/")
        if not norm_pat:
            continue
        pat_lower = norm_pat.lower()
        prepared.append((pat_lower, "/" in pat_lower))
    return tuple(prepared)


def should_exclude(relative_path: str, patterns: Iterable[str]) -> bool:
    """Return True if relative_path matches any gitignore-style glob exclusion rule.

    Supports:
    - Directory or filename segment matches (e.g., ``node_modules``, ``.venv``, ``Thumbs.db``)
    - Wildcard extension or filename matches (e.g., ``*.tmp``, ``~$*``)
    - Nested path globs (e.g., ``build/*``, ``src/generated/*.py``, ``dist/``)
    """
    norm_path = normalize_rel_path(relative_path)
    if not norm_path:
        return False

    prepared = _prepare_patterns(tuple(patterns))
    if not prepared:
        return False

    norm_lower = norm_path.lower()
    segments_lower = [seg for seg in norm_lower.split("/") if seg]

    for pat_lower, has_slash in prepared:
        # Full relative path match (case-insensitive for Windows compatibility)
        if fnmatch.fnmatchcase(norm_lower, pat_lower):
            return True

        # Prefix directory match for nested patterns like "build/output"
        if norm_lower.startswith(pat_lower + "/"):
            return True

        # If the pattern has no slash, test against every individual path segment
        if not has_slash:
            for seg in segments_lower:
                if fnmatch.fnmatchcase(seg, pat_lower):
                    return True
        else:
            # Also match nested globs against subpath suffixes (e.g. "a/build/x.o" vs "build/*")
            for idx in range(len(segments_lower)):
                subpath = "/".join(segments_lower[idx:])
                if fnmatch.fnmatchcase(subpath, pat_lower):
                    return True

    return False
