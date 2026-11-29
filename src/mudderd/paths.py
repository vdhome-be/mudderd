from __future__ import annotations

import json
import re
import os
import tempfile
from pathlib import Path
from typing import Any


def home() -> Path:
    p = Path(os.environ.get("MUDDER_HOME", Path.home() / ".mudder"))
    p.mkdir(parents=True, exist_ok=True)
    return p


NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def check_name(name: str) -> str:
    """Session names become file names: letters, digits, _ and - only (no paths)."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError(f"invalid session name {name!r}: use 1-40 of A-Z a-z 0-9 _ -")
    return name


def session_file(name: str) -> Path:
    return home() / f"{check_name(name)}.json"


def log_path(name: str) -> Path:
    return home() / f"{check_name(name)}.log"


def events_path(name: str) -> Path:
    return home() / f"{check_name(name)}.events.jsonl"


def lock_path(name: str) -> Path:
    return home() / f"{check_name(name)}.lock"


def lock_held(name: str) -> bool:
    """True when a live daemon holds this session's lock (probe without keeping it)."""
    lp = lock_path(name)
    if not lp.exists():
        return False
    try:
        f = open(lp, "a+")
    except OSError:
        return True
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        f.close()


def atomic_write_json(path: Path, data: Any) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
