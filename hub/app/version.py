"""Single source of the app version: the `VERSION` file at the repository/install root.

The launcher passes `WIBEMUSIC_VERSION` (read from the installed `VERSION`), the installer takes its
`AppVersion` from the same file, and the Hub reads the file itself when the variable is absent (a dev run).
"""

from __future__ import annotations

import os
from pathlib import Path

FALLBACK = "0.2.0"


def version_file() -> Path | None:
    """`VERSION` next to the install root or the repository root; None in a bare checkout without it."""
    here = Path(__file__).resolve()
    for base in here.parents:
        candidate = base / "VERSION"
        if candidate.is_file():
            return candidate
    return None


def version() -> str:
    env = os.environ.get("WIBEMUSIC_VERSION", "").strip()
    if env:
        return env
    path = version_file()
    if path is not None:
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        if text:
            return text
    return FALLBACK


def built_at() -> str | None:
    """When the installer was built (`BUILD_INFO` next to VERSION, passed by the launcher); None for a dev run."""
    env = os.environ.get("WIBEMUSIC_BUILT_AT", "").strip()
    return env or None
