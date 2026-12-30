"""Room graph built from GMCP Room.Info, stored in SQLite, with BFS routing.

One database per world (host:port) under ~/.mudder/maps/. IRE-style Room.Info gives
exits as {direction: destination_room_num}, so every visit also teaches us the
neighbours' numbers before we have been there.
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections import deque
from pathlib import Path
from typing import Any

DIRECTION_ALIASES = {"north": "n", "south": "s", "east": "e", "west": "w", "northeast": "ne", "northwest": "nw",
                     "southeast": "se", "southwest": "sw", "up": "u", "down": "d", "in": "in", "out": "out"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    num INTEGER PRIMARY KEY,
    name TEXT,
    area TEXT,
    environment TEXT,
    visits INTEGER NOT NULL DEFAULT 0,
    first_seen REAL,
    last_seen REAL
);
CREATE TABLE IF NOT EXISTS exits (
    src INTEGER NOT NULL,
    dir TEXT NOT NULL,
    dst INTEGER,
    PRIMARY KEY (src, dir)
);
CREATE INDEX IF NOT EXISTS exits_dst ON exits(dst);
"""


MAX_TEXT = 200
MAX_DIR = 32
MAX_EXITS = 40
MAX_ROOM_NUM = 2**62
MAX_ROOMS = 20000  # per world; beyond this new rooms are not recorded (room-spam guard)
SAFE_EXIT = re.compile(r"^[A-Za-z0-9_-]{1,20}$")  # exits become commands: one plain word only


def _room_num(v: Any) -> int | None:
    """Room numbers are non-negative ints (or digit strings, as IRE sometimes sends)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        n = v
    elif isinstance(v, str) and v.strip().isascii() and v.strip().isdigit() and len(v.strip()) < 19:
        n = int(v.strip())
    else:
        return None
    return n if 0 <= n < MAX_ROOM_NUM else None


def _text(v: Any, limit: int = MAX_TEXT) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str):
        v = str(v) if isinstance(v, (int, float)) else None
        if v is None:
            return None
    v = "".join(ch for ch in v if ch.isprintable())
    return v[:limit]


def db_path(home: Path, host: str, port: int) -> Path:
    d = home / "maps"
    d.mkdir(parents=True, exist_ok=True)
    return d / (re.sub(r"[^A-Za-z0-9.-]", "_", f"{host}_{port}") + ".sqlite")


class Mapper:
    def __init__(self, path: Path | str) -> None:
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)
        self.current: int | None = None

    def close(self) -> None:
        self.db.close()

    def _full(self) -> bool:
        return self.db.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] >= MAX_ROOMS

    # -- learning -------------------------------------------------------
    def observe(self, info: Any) -> int | None:
        """Record a Room.Info payload; returns the room number. Hostile input is clipped, never fatal."""
        if not isinstance(info, dict):
            return None
        num = _room_num(info.get("num"))
        if num is None:
            return None
        info = {k: _text(info.get(k)) for k in ("name", "area", "environment")} | {"exits": info.get("exits")}
        if self._full() and not self.db.execute("SELECT 1 FROM rooms WHERE num = ?", (num,)).fetchone():
            self.current = num
            return num
        now = time.time()
        with self.db:
            self.db.execute(
                """INSERT INTO rooms (num, name, area, environment, visits, first_seen, last_seen)
                   VALUES (?, ?, ?, ?, 1, ?, ?)
                   ON CONFLICT(num) DO UPDATE SET
                     name = excluded.name, area = excluded.area, environment = excluded.environment,
                     visits = rooms.visits + CASE WHEN ? THEN 1 ELSE 0 END, last_seen = excluded.last_seen""",
                (num, info.get("name"), info.get("area"), info.get("environment"), now, now, num != self.current),
            )
            exits = info.get("exits") or {}
            if isinstance(exits, dict):
                for d, dst in list(exits.items())[:MAX_EXITS]:
                    d = _text(d, MAX_DIR)
                    if not d or not SAFE_EXIT.match(d):
                        continue  # never store an exit name we would not send as a command
                    dst_i = _room_num(dst)
                    self.db.execute(
                        """INSERT INTO exits (src, dir, dst) VALUES (?, ?, ?)
                           ON CONFLICT(src, dir) DO UPDATE SET dst = COALESCE(excluded.dst, exits.dst)""",
                        (num, str(d), dst_i),
                    )
                    if dst_i is not None and not self._full():  # known neighbour, not yet visited
                        self.db.execute("INSERT OR IGNORE INTO rooms (num, visits) VALUES (?, 0)", (dst_i,))
                    elif dst_i is not None and not self.db.execute("SELECT 1 FROM rooms WHERE num=?", (dst_i,)).fetchone():
                        self.db.execute("UPDATE exits SET dst = NULL WHERE src = ? AND dir = ?", (num, d))
        self.current = num
        return num

    def correct_exit(self, src: int | None, direction: str, dst: int) -> None:
        """Self-heal: a walk showed this exit leads to dst, whatever the map believed."""
        dst = _room_num(dst)
        if src is None or dst is None or dst == src or not SAFE_EXIT.match(str(direction)):
            return
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO rooms (num, visits) VALUES (?, 0)", (dst,))
            self.db.execute(
                "INSERT INTO exits (src, dir, dst) VALUES (?, ?, ?) "
                "ON CONFLICT(src, dir) DO UPDATE SET dst = excluded.dst",
                (src, direction, dst),
            )

    def repair(self) -> dict[str, int]:
        """Self-heal the database: clear exits pointing at missing rooms, reset bad counters, check integrity."""
        ok = self.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        with self.db:
            orphans = self.db.execute(
                "UPDATE exits SET dst = NULL WHERE dst IS NOT NULL AND dst NOT IN (SELECT num FROM rooms)"
            ).rowcount
            bad = self.db.execute("UPDATE rooms SET visits = 0 WHERE visits < 0 OR visits IS NULL").rowcount
        return {"integrity_ok": int(ok), "orphan_exits_cleared": orphans, "bad_visit_counts_reset": bad}

    # -- queries --------------------------------------------------------
    def room(self, num: int) -> dict[str, Any] | None:
        r = self.db.execute("SELECT num, name, area, visits FROM rooms WHERE num = ?", (num,)).fetchone()
        return dict(zip(("num", "name", "area", "visits"), r)) if r else None

    def _neighbours(self, num: int) -> list[tuple[str, int | None]]:
        return self.db.execute("SELECT dir, dst FROM exits WHERE src = ? ORDER BY dir", (num,)).fetchall()

    def bfs(self, start: int) -> dict[int, tuple[int, str] | None]:
        """Predecessor map over known exits: room -> (previous room, direction)."""
        prev: dict[int, tuple[int, str] | None] = {start: None}
        q = deque([start])
        while q:
            cur = q.popleft()
            for d, dst in self._neighbours(cur):
                if dst is not None and dst not in prev:
                    prev[dst] = (cur, d)
                    q.append(dst)
        return prev

    @staticmethod
    def _path(prev: dict[int, tuple[int, str] | None], goal: int) -> list[str]:
        steps: list[str] = []
        while prev[goal] is not None:
            p, d = prev[goal]  # type: ignore[misc]
            steps.append(d)
            goal = p
        return steps[::-1]

    def route(self, start: int, target: str | int) -> dict[str, Any]:
        """Path from start to: an exit of this room (one step), a room num, a room name (exact first, then a
        substring of 3+ characters), or 'unexplored' (nearest unvisited)."""
        prev = self.bfs(start)
        order = list(prev)  # BFS order = nearest first
        t = str(target).strip()
        goal: int | None = None
        exits = dict(self._neighbours(start))
        step = t.casefold()
        step = step if step in exits else DIRECTION_ALIASES.get(step, step)
        if step in exits:  # a direction: agents naturally say mud_go("s")
            dst = exits[step]
            return {"to": self.room(dst) if dst is not None else {"num": None, "name": None}, "steps": [step]}
        if t.lstrip("#").isascii() and t.lstrip("#").isdigit():
            goal = int(t.lstrip("#"))
            if goal not in prev:
                return {"error": f"room {goal} is not reachable over known exits; explore towards it first"}
        elif t.lower() in ("unexplored", "frontier", "?"):
            goal = next((n for n in order if (self.room(n) or {}).get("visits", 0) == 0), None)
            if goal is None:
                return {"error": "no unexplored room reachable; every known exit leads somewhere visited"}
        else:
            # exact name first; a substring only from 3 characters ("s" must not match "Forest Edge")
            rows = self.db.execute("SELECT num FROM rooms WHERE lower(name) = lower(?)", (t,)).fetchall()
            if not rows and len(t) >= 3:
                # instr, not LIKE: '%' and '_' in a target must be literal
                rows = self.db.execute("SELECT num FROM rooms WHERE instr(lower(name), lower(?)) > 0", (t,)).fetchall()
            matches = [n for n in order if (n,) in rows]
            if not matches:
                known = [r[0] for r in rows]
                why = "known but not reachable" if known else "no known room has that name"
                return {"error": f"{why}: {t!r}. Try `unexplored` to keep mapping."}
            goal = matches[0]
        return {"to": self.room(goal), "steps": self._path(prev, goal)}

    def describe(self, num: int | None, frontier: int = 3) -> dict[str, Any]:
        """Current room with exits annotated, map totals, and nearest unexplored rooms."""
        totals = self.db.execute("SELECT COUNT(*), SUM(visits > 0) FROM rooms").fetchone()
        out: dict[str, Any] = {"rooms_known": totals[0], "rooms_visited": totals[1] or 0}
        if num is None:
            out["here"] = None
            return out
        exits = {}
        for d, dst in self._neighbours(num):
            r = self.room(dst) if dst is not None else None
            exits[d] = {"to": dst, "name": r and r["name"], "visited": bool(r and r["visits"])}
        out["here"] = {**(self.room(num) or {"num": num}), "exits": exits}
        prev = self.bfs(num)
        near = []
        for n in prev:
            r = self.room(n)
            if r and r["visits"] == 0:
                near.append({"num": n, "steps": self._path(prev, n)})
                if len(near) >= frontier:
                    break
        out["nearest_unexplored"] = near
        return out
