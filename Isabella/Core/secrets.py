"""Read private settings from the environment or from the local .env file.

Values are returned to the caller and never copied into the process environment,
so child processes cannot inherit them by accident.
"""

import os
from pathlib import Path

from .config import PROJECT_ROOT


ENV_PATH = PROJECT_ROOT / ".env"


def read_env_file(path: Path | None = None) -> dict[str, str]:
    target = path or ENV_PATH
    values: dict[str, str] = {}
    try:
        lines = target.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return values
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        name, value = text.split("=", 1)
        values[name.strip()] = value.strip().strip("\"'")
    return values


def read_setting(name: str, path: Path | None = None) -> str | None:
    return os.environ.get(name) or read_env_file(path).get(name) or None
