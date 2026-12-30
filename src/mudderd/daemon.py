"""Background process that owns one MUD session and serves a local JSON-lines control port.

Started by `mud start`; not meant to be run by hand. Control file:
~/.mudder/<name>.json with the port and a random token.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import os
import secrets
import time
from typing import Any

from .mapper import SAFE_EXIT, Mapper, db_path
from .paths import atomic_write_json, home, log_path, session_file
from . import __version__
from .failures import REFUSE_AFTER, FailureMemory, failure_line
from .guard import Guard
from .monitor import EventLog
from .paths import events_path, lock_path
from .policy import IRE_DOMAINS, reconnect_allowed, resolve_mode
from .protocol import OPS, UNTRUSTED_NOTE, role_of
from .session import MudSession, clip

AGENT_MIN_INTERVAL = 0.5  # seconds between agent commands
AGENT_MAX_PER_MIN = 30
RECONNECT_BACKOFF = (2, 4, 8, 16, 30)
RECONNECT_WINDOW_S = 600
RECONNECT_MAX_PER_WINDOW = 3

MAX_PENDING = 10
MAX_REASON = 200

# Self-advertised surface lives in protocol.py (shared with CLI and adapters).


class Hub:
    def __init__(
        self, session: MudSession, mode: str, name: str, mapper: Mapper | None = None, reconnect: bool = False
    ) -> None:
        self.session = session
        self.reconnect = reconnect
        self.reconnect_info: dict[str, Any] = {"enabled": reconnect, "attempts": 0, "last_error": None}
        self._reconnect_task: asyncio.Task[None] | None = None
        self._reconnect_times: list[float] = []
        self.awaiting_login = False
        if reconnect:
            session.close_listeners.append(self._on_remote_close)
        self.mapper = mapper
        if mapper is not None:
            session.room_listeners.append(mapper.observe)
        self.mode = mode
        self.name = name
        self.pending: dict[int, dict[str, Any]] = {}
        self._ids = itertools.count(1)
        self._agent_times: list[float] = []
        self._rate_lock = asyncio.Lock()
        self.stop_event = asyncio.Event()
        self.events = EventLog(self, path=None)
        session.gmcp_listeners.append(self.events.on_gmcp)
        self.guard = Guard(session)
        self.failures = FailureMemory(mapper.db) if mapper is not None else None
        session.gmcp_listeners.append(self.guard.observe_gmcp)
        session.line_listeners.append(self.guard.observe_text)

    async def handle(self, req: dict[str, Any]) -> dict[str, Any]:
        op = req.get("op")
        s = self.session
        if op == "read":
            r = await s.read(int(req.get("since", 0)), float(req.get("wait", 0)), int(req.get("limit", 60)))
            r["notice"] = UNTRUSTED_NOTE
            return r
        if op == "wait":
            hit = await s.wait_for(str(req["pattern"]), int(req.get("since", 0)), min(float(req.get("wait_s", req.get("timeout", 10))), 60.0),
                                   literal=bool(req.get("_literal")))
            return {"match": hit, "last_seq": s.seq}
        if op == "capabilities":
            return self.capabilities()
        if op == "state":
            st = s.summary()
            st.update(mode=self.mode, pending=len(self.pending), notice=UNTRUSTED_NOTE)
            if self.reconnect:
                st["reconnect"] = self.reconnect_info
            if self.failures is not None:
                here = self.failures.here(self._here())
                if here:
                    st["failed_here"] = here
            if req.get("full"):
                st["gmcp"] = clip(s.gmcp, depth=4, items=50, strlen=500)
            return st
        if op == "act":  # agent
            return await self._act(str(req["cmd"]), str(req.get("reason", "")))
        if op == "map":
            return self._map(req.get("target"))
        if op == "go":  # agent
            return await self._go(str(req["target"]))
        if op == "pending":
            return {"pending": [{"id": k, **v} for k, v in self.pending.items()], "mode": self.mode}
        if op == "events":
            return self.events.since(int(req.get("since", 0) or 0), int(req.get("limit", 200) or 200),
                                     bool(req.get("polls", False)))
        if op == "stats":
            return self.events.stats()
        if op == "send":  # human
            seq = await s.send(str(req["cmd"]), secret=bool(req.get("secret")))
            if not req.get("secret"):
                self._watch_outcome(str(req["cmd"]), seq)
            return {"sent": True, "seq": seq}
        if op == "approve":  # human
            return await self._approve(req.get("id"))
        if op == "reject":  # human
            ids = list(self.pending) if req.get("id") in (None, "all") else [int(req["id"])]
            for i in ids:
                self.pending.pop(i, None)
            return {"rejected": ids}
        if op == "stop":  # human
            self.stop_event.set()
            return {"stopping": True}
        return {"error": f"unknown op {op!r}; available: {', '.join(OPS)} (see op=capabilities)"}

    def capabilities(self) -> dict[str, Any]:
        feats = ["gmcp", "map", "route-walk", "secret-redaction"] + (["reconnect"] if self.reconnect else [])
        return {
            "name": "mudder",
            "version": __version__,
            "session": self.name,
            "host": self.session.host,
            "port": self.session.port,
            "mode": self.mode,
            "policy": {
                "auto": "agent commands go straight to the MUD",
                "advise": "agent commands are proposals; a human approves each",
                "pinned_advise_domains": list(IRE_DOMAINS),
                "reconnect": "transport only, never logs in; off for remote and Iron Realms hosts",
            },
            "limits": {"agent_per_min": AGENT_MAX_PER_MIN, "agent_min_interval_s": AGENT_MIN_INTERVAL},
            "ops": {k: {"role": r, "help": h} for k, (r, h) in OPS.items()},
            "features": feats,
        }

    # -- self-healing: reconnect after a remote drop ----------------------
    def _on_remote_close(self) -> None:
        if self.stop_event.is_set() or (self._reconnect_task and not self._reconnect_task.done()):
            return
        now = time.monotonic()
        self._reconnect_times = [t for t in self._reconnect_times if now - t < RECONNECT_WINDOW_S]
        if len(self._reconnect_times) >= RECONNECT_MAX_PER_WINDOW:
            self.reconnect_info["last_error"] = "reconnect budget spent: the server keeps dropping us"
            self.events.emit("session", "reconnect_gave_up", {"window_s": RECONNECT_WINDOW_S})
            asyncio.get_running_loop().create_task(
                self.session._add("sys", "reconnect gave up (server keeps dropping the link); operator: mud stop, mud start"))
            return
        self._reconnect_times.append(now)
        self._reconnect_task = asyncio.get_running_loop().create_task(self._reconnect_loop())

    async def _reconnect_loop(self, backoff: tuple[float, ...] | None = None) -> None:
        for delay in backoff or RECONNECT_BACKOFF:
            await asyncio.sleep(delay)
            if self.stop_event.is_set():
                return
            self.reconnect_info["attempts"] += 1
            try:
                await self.session.connect()
                self.awaiting_login = True
                await self.session._add("sys", "reconnected; the game needs a login again (human: mud send --secret)")
                self.events.emit("session", "reconnected", {"attempt": self.reconnect_info["attempts"]})
                self.reconnect_info["last_error"] = None
                return
            except Exception as exc:
                self.reconnect_info["last_error"] = f"{type(exc).__name__}: {exc}"
                self.events.emit("session", "reconnect_failed", {"error": self.reconnect_info["last_error"][:200]})
                await self.session._add("sys", f"reconnect attempt {self.reconnect_info['attempts']} failed: {exc}")
        await self.session._add("sys", "reconnect gave up; operator: `mud stop` then `mud start`")

    def _closed_error(self) -> dict[str, Any] | None:
        if self.session.connected:
            return None
        if self._reconnect_task and not self._reconnect_task.done():
            return {"error": "not connected: reconnecting (self-healing). Wait, then mud_state; "
                             "a human must log in again after it reconnects."}
        return {"error": "not connected: the MUD closed the link. Tell the operator; "
                         "they restart it with `mud stop` and `mud start`."}

    async def _act(self, cmd: str, reason: str) -> dict[str, Any]:
        if (err := self._closed_error()) is not None:
            return err
        if self.awaiting_login:
            if self.session.gmcp.get("Room.Info"):
                self.awaiting_login = False
            else:
                return {"error": "reconnected and back at the login screen: a human must log in "
                                 "(mud send --secret / --secret-file); agent commands wait until then."}
        if "\n" in cmd or "\r" in cmd:
            return {"error": "one command per call; no newlines. Send the next command in a new call."}
        if not cmd.strip() or not cmd.isprintable() or len(cmd) > 400:
            return {"error": "command must be 1-400 printable characters (no control or escape codes)."}
        reason = "".join(c for c in reason if c.isprintable())[:MAX_REASON]
        if (why := self.guard.refuse(cmd)) is not None:  # model-independent guards (guard.py)
            self.guard.blocked += 1
            return {"error": why}
        known = self.failures.count(self._here(), cmd) if self.failures is not None else 0
        if known >= REFUSE_AFTER:
            said = self.failures.last_text(self._here(), cmd)
            return {"error": f"'{cmd}' already failed {known} times in this room (the game said: {said!r}). "
                             "Try something else; mud_state lists what failed here."}
        warning = ({"warning": f"'{cmd}' failed here before (the game said: "
                               f"{self.failures.last_text(self._here(), cmd)!r})."} if known else {})
        gate = self.guard.needs_human(cmd)
        if self.mode == "advise" or gate is not None:
            if len(self.pending) >= MAX_PENDING:
                return {"error": f"{MAX_PENDING} proposals already waiting; wait for the human before proposing more."}
            pid = next(self._ids)
            self.pending[pid] = {"cmd": cmd, "reason": reason, "t": time.time(), "gate": gate}
            if gate is not None:
                self.guard.gated += 1
            return {
                "proposed": True,
                "id": pid,
                "note": gate or "advise mode: a human must approve this in `mud watch`. Read output later to see if it ran.",
                **warning,
            }
        async with self._rate_lock:  # serialise: parallel calls must not slip past the limit
            now = time.monotonic()
            self._agent_times = [t for t in self._agent_times if now - t < 60]
            if len(self._agent_times) >= AGENT_MAX_PER_MIN:
                return {"error": f"rate limit: {AGENT_MAX_PER_MIN} commands/min. Wait, then read output before acting."}
            if self._agent_times and now - self._agent_times[-1] < AGENT_MIN_INTERVAL:
                await asyncio.sleep(AGENT_MIN_INTERVAL - (now - self._agent_times[-1]))
            self._agent_times.append(time.monotonic())
            seq = await self.session.send(cmd)
        self._watch_outcome(cmd, seq)
        return {"sent": True, "seq": seq, **warning}

    # -- failed-action memory ------------------------------------------------
    def _watch_outcome(self, cmd: str, seq: int) -> None:
        """After a command goes out, read the first lines of the answer and remember a failure."""
        if self.failures is not None:
            asyncio.get_running_loop().create_task(self._outcome(cmd, seq, self._here()))

    async def _outcome(self, cmd: str, seq: int, room: int | None) -> None:
        if room is None:
            return
        r = await self.session.read(seq, wait=2.0, limit=20)
        lines = [ln["text"] for ln in r["lines"] if ln["kind"] == "out" and ln["text"].strip()]
        if not lines:
            return
        said = failure_line(lines)
        if said is not None:
            n = self.failures.record(room, cmd, said)
            self.events.emit("failure", cmd, {"room": room, "count": n, "said": said})
        elif self.failures.count(room, cmd):
            self.failures.forget(room, cmd)  # it worked this time

    def _here(self) -> int | None:
        info = self.session.gmcp.get("Room.Info") or {}
        try:
            return int(info["num"])
        except (KeyError, TypeError, ValueError):
            return None

    def _map(self, target: Any) -> dict[str, Any]:
        if self.mapper is None:
            return {"error": "no map for this session"}
        here = self._here()
        if target:
            if here is None:
                return {"error": "current room unknown (no GMCP Room.Info yet); try `look`"}
            return self.mapper.route(here, target)
        return self.mapper.describe(here)

    async def _go(self, target: str) -> dict[str, Any]:
        if (err := self._closed_error()) is not None:
            return err
        r = self._map(target)
        if "error" in r:
            return r
        steps = r["steps"]
        if not steps:
            return {"arrived": True, "room": r["to"], "steps": [], "note": "already here: nothing to walk"}
        if self.mode == "advise":
            if len(self.pending) >= MAX_PENDING:
                return {"error": f"{MAX_PENDING} proposals already waiting; wait for the human before proposing more."}
            pid = next(self._ids)
            name = "".join(c for c in str(r["to"]["name"] or r["to"]["num"]) if c.isprintable())[:60]
            self.pending[pid] = {"cmd": "walk: " + " ".join(steps), "steps": steps, "origin": self._here(),
                                 "reason": f"route to {name}", "t": time.time()}
            return {"proposed": True, "id": pid, "steps": steps,
                    "note": "advise mode: the human approves the whole route in `mud watch`."}
        return await self._walk(steps)

    async def _walk(self, steps: list[str]) -> dict[str, Any]:
        """Send steps one at a time; stop as soon as a step does not move us where the map expects."""
        s = self.session
        done: list[str] = []
        for step in steps:
            if not SAFE_EXIT.match(step):
                return {"stopped": True, "done": done, "failed_step": step[:40],
                        "reason": "unsafe exit name refused (exits must be one plain word)"}
            here = self._here()
            expected = None
            if self.mapper is not None and here is not None:
                row = self.mapper.db.execute("SELECT dst FROM exits WHERE src=? AND dir=?", (here, step)).fetchone()
                expected = row[0] if row else None
            before_room, before_seq = s.room_seq, s.seq
            if self.mode == "auto":
                res = await self._act(step, "walk")
                if "error" in res:
                    return {"stopped": True, "done": done, "reason": res["error"]}
            else:
                await s.send(step)
            moved = await s.wait_room(before_room, timeout=5.0)
            now = self._here()
            if moved and now == here:  # same-room refresh, not a move
                moved = await s.wait_room(s.room_seq, timeout=2.0) and self._here() != here
                now = self._here()
            if moved and expected is not None and now is not None and now != expected and self.mapper is not None:
                self.mapper.correct_exit(here, step, now)  # self-heal: learn where this exit really goes
            if not moved or (expected is not None and now != expected):
                tail = [ln.text for ln in s.lines if ln.seq > before_seq and ln.kind == "out"][-4:]
                return {"stopped": True, "done": done, "failed_step": step, "room": now,
                        "reason": "no room change" if not moved else f"arrived in {now}, map expected {expected}",
                        "output": tail}
            done.append(step)
        return {"arrived": True, "steps": done, "room": self.mapper.room(self._here()) if self.mapper else self._here()}

    async def _approve(self, pid: Any) -> dict[str, Any]:
        if not self.pending:
            return {"error": "nothing pending"}
        if pid in (None, "", "last"):
            if len(self.pending) != 1:
                return {"error": f"{len(self.pending)} proposals pending: approve one by id (see `mud pending`)"}
            key = next(iter(self.pending))
        else:
            key = int(pid)
        item = self.pending.pop(key, None)
        if item is None:
            return {"error": f"no pending id {key}; see `mud pending`"}
        if "steps" in item:
            if item.get("origin") is not None and item["origin"] != self._here():
                return {"error": f"stale route {key}: it was planned from room {item['origin']}, "
                                 f"you are in {self._here()}. The agent must propose it again."}
            return {"id": key, **(await self._walk(item["steps"]))}
        seq = await self.session.send(item["cmd"])
        self._watch_outcome(item["cmd"], seq)
        return {"sent": True, "id": key, "cmd": item["cmd"], "seq": seq}


async def dispatch(hub: Hub, token: str | dict[str, str], raw: bytes) -> dict[str, Any]:
    """One control request -> one response dict. Never raises (the daemon must survive any input).

    token: {"agent": ..., "human": ...}; the agent token may call agent ops only.
    A plain string is accepted as a token valid for every role (tests, single-user tools).
    """
    try:
        req = json.loads(raw)
        if not isinstance(req, dict):
            return {"error": "request must be a JSON object"}
        tokens = token if isinstance(token, dict) else {"agent": token, "human": token}
        given = str(req.get("token", "")).encode()
        is_human = secrets.compare_digest(given, tokens["human"].encode())
        is_agent = is_human or secrets.compare_digest(given, tokens["agent"].encode())
        if not is_agent:
            return {"error": "bad token"}
        req.pop("_literal", None)
        if not is_human and req.get("op") == "wait":
            req["_literal"] = True  # agents never get to run a regex inside the daemon
        if role_of(req.get("op")) == "human" and not is_human:
            hub.events.record_op("agent", req, {"error": "human-only op refused"})
            return {"error": f"op {req.get('op')!r} is human-only; the agent token cannot call it"}
        resp = await hub.handle(req)
        resp = resp if isinstance(resp, dict) else {"error": "internal: non-dict response"}
        hub.events.record_op("human" if is_human and role_of(req.get("op")) == "human" else "agent", req, resp)
        return resp
    except Exception as exc:  # report, never crash the daemon
        return {"error": f"{type(exc).__name__}: {exc}"}


async def serve(name: str, host: str, port: int, mode: str | None, reconnect: bool | None = None) -> None:
    mode = resolve_mode(host, mode)
    session = MudSession(host, port, log_path=log_path(name))
    lock = _single_instance(name)  # one daemon per session name, held for our lifetime
    hub = Hub(session, mode, name, Mapper(db_path(home(), host, port)), reconnect=reconnect_allowed(host, reconnect))
    hub.events.path = events_path(name)
    hub.events.emit("session", "started", {"host": host, "port": port, "mode": mode})
    await session.connect()
    token = {"agent": secrets.token_hex(16), "human": secrets.token_hex(16)}

    async def on_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.readline()
            resp = await dispatch(hub, token, raw)
        except (ValueError, asyncio.LimitOverrunError):
            resp = {"error": "request too large (limit 1 MiB)"}
        writer.write((json.dumps(resp) + "\n").encode())
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(on_client, "127.0.0.1", 0, limit=1 << 20)
    ctl_port = server.sockets[0].getsockname()[1]
    atomic_write_json(
        session_file(name),
        {"pid": os.getpid(), "port": ctl_port, "agent_token": token["agent"], "human_token": token["human"],
         "host": host, "mud_port": port, "mode": mode},
    )
    try:
        async with server:
            await hub.stop_event.wait()
    finally:
        await session.close()
        session_file(name).unlink(missing_ok=True)
        lock.close()


def _single_instance(name: str) -> Any:
    """Hold an OS file lock for the daemon's life; a second daemon with the same name fails fast."""
    f = open(lock_path(name), "a+")
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise RuntimeError(f"session {name!r} is already running (lock held); `mud stop` it or use --name")
    return f


def main() -> None:
    ap = argparse.ArgumentParser(prog="mudderd.daemon")
    ap.add_argument("--name", default="default")
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--mode", choices=["auto", "advise"])
    ap.add_argument("--reconnect", choices=["on", "off"])
    a = ap.parse_args()
    rc = None if a.reconnect is None else a.reconnect == "on"
    try:
        asyncio.run(serve(a.name, a.host, a.port, a.mode, rc))
    except Exception as exc:
        err = session_file(a.name).with_suffix(".err")
        err.write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
