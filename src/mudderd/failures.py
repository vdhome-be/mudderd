"""Failed-action memory: notice when a command fails, remember it per room, warn before an agent repeats it.

Detection is deliberately simple and model-independent: after a command is sent, the first few lines of the
game's answer are matched against common failure replies (generic, Evennia and Iron Realms phrasings).
Memory lives in the room map's SQLite database, so it persists per world across sessions.
"""

from __future__ import annotations

import re
import time
from typing import Any

FAILURE_PATTERNS = [
    r"\bhuh\?",  # not anchored: the reply often lands on the prompt line ("100h> Huh?")
    r"\bwhat\?\s*$",
    r"\byou (?:cannot|can't|can not) go that way",
    r"\bthere is no exit in that direction",
    r"\balas, you cannot go that way",
    r"\bi (?:do not|don't) understand",
    r"\bcommand (?:'[^']*' )?(?:is )?not (?:found|available)",
    r"\bcould not find '",
    r"\byou (?:do not|don't) see (?:that|anyone|anything|any)\b",
    r"\byou see no\b",
    r"\bi do not recognise anything called that",
    r"\bi do not see anyone by that name",
    r"\byou cannot see that being here",
    r"\byou (?:can't|cannot) do that",
    r"\bnothing happens\b",
    r"\byou are not able to\b",
    r"\bthat is not a valid\b",
]
FAILURE_RE = re.compile("|".join(FAILURE_PATTERNS), re.IGNORECASE)
LOOK_AHEAD_LINES = 6
REFUSE_AFTER = 2  # an agent command that failed this many times in this room is refused
MAX_TEXT = 160

SCHEMA = """
CREATE TABLE IF NOT EXISTS failures (
    room INTEGER NOT NULL,
    cmd TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    last_text TEXT,
    last_ts REAL,
    PRIMARY KEY (room, cmd)
);
"""


def norm(cmd: str) -> str:
    return " ".join(cmd.casefold().split())[:120]


def failure_line(lines: list[str]) -> str | None:
    """The first line of a reply that reads as a failure, or None."""
    for text in lines[:LOOK_AHEAD_LINES]:
        if FAILURE_RE.search(text):
            return text.strip()[:MAX_TEXT]
    return None


class FailureMemory:
    def __init__(self, db: Any) -> None:
        self.db = db
        self.db.executescript(SCHEMA)

    def record(self, room: int, cmd: str, text: str) -> int:
        with self.db:
            self.db.execute(
                """INSERT INTO failures (room, cmd, count, last_text, last_ts) VALUES (?, ?, 1, ?, ?)
                   ON CONFLICT(room, cmd) DO UPDATE SET count = failures.count + 1,
                     last_text = excluded.last_text, last_ts = excluded.last_ts""",
                (room, norm(cmd), text[:MAX_TEXT], time.time()),
            )
        return self.count(room, cmd)

    def count(self, room: int | None, cmd: str) -> int:
        if room is None:
            return 0
        row = self.db.execute("SELECT count FROM failures WHERE room = ? AND cmd = ?", (room, norm(cmd))).fetchone()
        return row[0] if row else 0

    def last_text(self, room: int | None, cmd: str) -> str:
        if room is None:
            return ""
        row = self.db.execute("SELECT last_text FROM failures WHERE room = ? AND cmd = ?", (room, norm(cmd))).fetchone()
        return row[0] if row and row[0] else ""

    def here(self, room: int | None, limit: int = 5) -> list[dict[str, Any]]:
        if room is None:
            return []
        rows = self.db.execute(
            "SELECT cmd, count, last_text FROM failures WHERE room = ? ORDER BY last_ts DESC LIMIT ?", (room, limit)
        ).fetchall()
        return [{"cmd": c, "count": n, "said": t} for c, n, t in rows]

    def forget(self, room: int, cmd: str) -> None:
        """A command that later worked in this room is no longer a known failure."""
        with self.db:
            self.db.execute("DELETE FROM failures WHERE room = ? AND cmd = ?", (room, norm(cmd)))
