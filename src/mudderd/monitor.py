"""Monitoring: a structured event stream of what the agent (and the human) do, plus renderers.

Events are kept in memory (last 5000) and appended to ~/.mudder/<name>.events.jsonl, with
secrets redacted. Harness-agnostic: any adapter's actions arrive through the same control ops.

Event: {"id", "t", "kind", "actor", "what", "data"}
  kind: action  (act, go, send, approve, reject, stop, map/route queries)  -> actions level
        outcome is inside data: sent / proposed / walked / stopped / error
        room      (entered a room, from GMCP)                              -> actions level
        vitals    (health changed, from GMCP)                              -> actions level
        session   (started, reconnected, reconnect_failed)                 -> summary level
        poll      (read, state, pending, events, capabilities, wait)       -> debug level only
        gmcp      (any other GMCP package)                                 -> debug level only

Levels for `mud monitor`: summary < actions < full (adds game text) < debug (adds polls + gmcp).
"""

from __future__ import annotations

import json
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any

POLL_OPS = {"read", "state", "pending", "events", "stats", "capabilities", "wait"}
LEVELS = ("summary", "actions", "full", "debug")
MAX_EVENTS = 5000


def _short(v: Any, n: int = 120) -> Any:
    if isinstance(v, str):
        return v if len(v) <= n else v[:n] + "..."
    return v


class EventLog:
    def __init__(self, hub: Any, path: Path | None) -> None:
        self.hub = hub
        self.path = path
        self.buf: deque[dict[str, Any]] = deque(maxlen=MAX_EVENTS)
        self.next_id = 1
        self.started = time.time()
        self.counts: Counter[str] = Counter()
        self.errors = 0
        self.rooms_entered = 0
        self.walk_steps = 0
        self._last_hp: Any = None
        self._last_room: Any = None

    # -- recording --------------------------------------------------------
    def emit(self, kind: str, what: str, data: dict[str, Any] | None = None, actor: str = "harness") -> dict[str, Any]:
        redact = self.hub.session.redact
        clean = {k: (redact(v) if isinstance(v, str) else v) for k, v in (data or {}).items()}
        ev = {"id": self.next_id, "t": round(time.time(), 3), "kind": kind, "actor": actor, "what": redact(what), "data": clean}
        self.next_id += 1
        self.buf.append(ev)
        if self.path is not None and kind != "poll":
            try:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            except OSError:
                pass
        return ev

    def record_op(self, actor: str, req: dict[str, Any], resp: dict[str, Any]) -> None:
        from .protocol import OPS

        raw_op = req.get("op")
        op = raw_op if isinstance(raw_op, str) and raw_op in OPS else "<unknown>"
        self.counts[op] += 1
        if "error" in resp:
            self.errors += 1
        if op in POLL_OPS:
            if op != "events":  # do not record the monitor watching itself
                self.emit("poll", op, {"error": resp.get("error")} if "error" in resp else {}, actor)
            return
        data: dict[str, Any] = {}
        if op == "act":
            data["cmd"] = _short(str(req.get("cmd", "")))
            if req.get("reason"):
                data["reason"] = _short(str(req.get("reason")))
        elif op == "send":
            data["cmd"] = "***" if req.get("secret") else _short(str(req.get("cmd", "")))
        elif op in ("go", "map"):
            data["target"] = _short(str(req.get("target") or ""))
        elif op in ("approve", "reject"):
            data["id"] = req.get("id")
        if "error" in resp:
            data["outcome"], data["error"] = "error", _short(str(resp["error"]), 200)
        elif resp.get("proposed"):
            data["outcome"], data["proposal"] = "proposed", resp.get("id")
        elif resp.get("arrived"):
            data["outcome"], data["steps"] = "walked", resp.get("steps")
            self.walk_steps += len(resp.get("steps") or [])
        elif resp.get("stopped"):
            data["outcome"], data["steps"] = "stopped", resp.get("done")
            data["why"] = _short(str(resp.get("reason", "")), 160)
        elif resp.get("sent"):
            data["outcome"] = "sent"
        elif "rejected" in resp:
            data["outcome"] = "rejected"
        else:
            data["outcome"] = "ok"
        self.emit("action", op, data, actor)

    def on_gmcp(self, key: str, data: Any) -> None:
        if key == "Room.Info" and isinstance(data, dict):
            num = data.get("num")
            if num != self._last_room:
                self._last_room = num
                self.rooms_entered += 1
                self.emit("room", _short(str(data.get("name") or num), 80), {"num": num, "area": _short(str(data.get("area") or ""), 40)})
            return
        if key == "Char.Vitals" and isinstance(data, dict):
            hp = data.get("hp")
            if hp is not None and hp != self._last_hp:
                merged = self.hub.session.gmcp.get("Char.Vitals") or {}  # a partial update may omit maxhp
                maxhp = data.get("maxhp") or (merged.get("maxhp") if isinstance(merged, dict) else None) or "?"
                self.emit("vitals", f"hp {hp}/{maxhp}", {"hp": hp, "was": self._last_hp})
                self._last_hp = hp
            return
        self.emit("gmcp", _short(key, 60), {})

    # -- queries ----------------------------------------------------------
    def since(self, since: int, limit: int = 200, polls: bool = False) -> dict[str, Any]:
        evs = [e for e in self.buf if e["id"] > since and (polls or e["kind"] not in ("poll", "gmcp"))]
        return {"events": evs[-max(1, min(limit, 1000)):], "last_id": self.next_id - 1}

    def stats(self) -> dict[str, Any]:
        up = max(1.0, time.time() - self.started)
        acts = [e for e in self.buf if e["kind"] == "action" and e["actor"] == "agent" and e["t"] > time.time() - 60]
        s = self.hub.session.summary()
        return {
            "uptime_s": round(up),
            "mode": self.hub.mode,
            "connected": s.get("connected"),
            "room": (s.get("room") or {}).get("name"),
            "hp": (s.get("vitals") or {}).get("hp"),
            "maxhp": (s.get("vitals") or {}).get("maxhp"),
            "pending": len(self.hub.pending),
            "agent_actions_last_min": len(acts),
            "ops": dict(self.counts),
            "errors": self.errors,
            "rooms_entered": self.rooms_entered,
            "walk_steps": self.walk_steps,
            "reconnects": (self.hub.reconnect_info or {}).get("attempts", 0),
        }


# -- rendering (used by the CLI; pure functions so any UI can reuse them) ---------
def visible(ev: dict[str, Any], level: str) -> bool:
    rank = LEVELS.index(level)
    if ev["kind"] in ("poll", "gmcp"):
        return rank >= 3
    if ev["kind"] == "session":
        return True
    return rank >= 1


def render_event(ev: dict[str, Any], safe: Any = str) -> str:
    ts = time.strftime("%H:%M:%S", time.localtime(ev["t"]))
    d = ev.get("data") or {}
    who = {"agent": "AGENT", "human": "HUMAN", "harness": "-----"}.get(ev["actor"], ev["actor"])
    if ev["kind"] == "action":
        what = ev["what"]
        detail = d.get("cmd") or d.get("target") or (f"#{d['id']}" if d.get("id") is not None else "")
        out = d.get("outcome", "")
        extra = ""
        if out == "walked":
            extra = " " + " ".join(d.get("steps") or [])
        elif out == "stopped":
            extra = f" after {d.get('steps')}: {d.get('why')}"
        elif out == "error":
            extra = f": {d.get('error')}"
        elif out == "proposed":
            extra = f" #{d.get('proposal')}"
        why = f"  ({d['reason']})" if d.get("reason") else ""
        return safe(f"{ts} {who} {what} {detail} -> {out}{extra}{why}")
    if ev["kind"] == "room":
        return safe(f"{ts}       enter {ev['what']} [#{d.get('num')}]")
    if ev["kind"] == "vitals":
        return safe(f"{ts}       {ev['what']}")
    if ev["kind"] == "failure":
        return safe(f"{ts}       failed: {ev['what']} (x{d.get('count')}): {d.get('said')}")
    return safe(f"{ts} {who} {ev['kind']} {ev['what']} {json.dumps(d) if d else ''}".rstrip())


def render_summary(st: dict[str, Any]) -> str:
    hp = f"{st.get('hp')}/{st.get('maxhp')}" if st.get("hp") is not None else "?"
    link = "up" if st.get("connected") else "DOWN"
    return (f"[{link}] {st.get('room') or '?'} | hp {hp} | mode {st.get('mode')} | pending {st.get('pending')} | "
            f"agent {st.get('agent_actions_last_min')}/min | room entries {st.get('rooms_entered')} | "
            f"errors {st.get('errors')} | reconnects {st.get('reconnects')}")
