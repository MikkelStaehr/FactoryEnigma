"""Load environment variables from .env.local and .env (no extra dependency).

Variables already set in the environment always win; ``.env.local`` wins over
``.env``. Values are never printed or logged.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILES = (".env.local", ".env")  # first match wins


def parse(text: str) -> dict[str, str]:
    """``KEY=value`` lines; ignores blanks and comments; strips ``export`` and quotes."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:  # inline comment after an unquoted value
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def load_env_files(directories: Iterable[Path] | None = None) -> list[str]:
    """Set unset variables from .env.local, then .env, in each directory.

    Returns the names (never the values) of the variables that were set.
    """
    dirs = list(directories) if directories is not None else _default_dirs()
    loaded: list[str] = []
    for directory in dirs:
        for name in ENV_FILES:
            path = directory / name
            if not path.is_file():
                continue
            for key, value in parse(path.read_text(encoding="utf-8")).items():
                if key not in os.environ:
                    os.environ[key] = value
                    loaded.append(key)
    return loaded


def _default_dirs() -> list[Path]:
    dirs = [REPO_ROOT]
    cwd = Path.cwd().resolve()
    if cwd != REPO_ROOT:
        dirs.append(cwd)
    return dirs
