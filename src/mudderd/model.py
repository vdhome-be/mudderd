"""Abstract state model of a mudderd session, used to simulate and walk states in tests.

The real system (daemon Hub + MudSession) must behave like this model: for every
(state, event) the model says which outcome kinds are allowed and what the next
state is. tests/model/ drives random event sequences against the real Hub and
checks each response against the model, plus the invariants below.

Abstract state: (conn, mode, pending)
  conn:    "prelogin" connected, no Room.Info yet
           "in_world" Room.Info known
           "closed"   remote side closed the link
  mode:    "auto" | "advise" (fixed for the life of a session)
  pending: 0, 1 or 2 (2 means "two or more" proposals waiting)

Outcome kinds, classified from a Hub response by `outcome()`:
  sent, proposed, walked, rejected, data, error

Invariants (checked by the simulator, documented in docs/model.md):
  I1 advise mode: agent events never put a command on the wire.
  I2 a secret sent with secret=True never appears in lines, logs, map or responses.
  I3 seq is monotonic; read(since) only returns lines with seq > since.
  I4 map integrity: every exit destination exists as a room row; visits >= 0.
  I5 no control request raises out of dispatch; every response is a dict.
  I6 Iron Realms hosts never resolve to auto mode.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

CONN = ("prelogin", "in_world", "closed")
MODES = ("auto", "advise")
EVENTS = (
    "room_info",  # server pushes Room.Info (we trigger it with a human 'look' / login)
    "agent_act",
    "agent_go",
    "agent_read",
    "agent_state",
    "agent_map",
    "human_send",
    "approve",
    "reject",
    "remote_close",
)


@dataclass(frozen=True)
class S:
    conn: str
    mode: str
    pending: int

    def with_(self, **kw: Any) -> "S":
        return S(**{**self.__dict__, **kw})


def _inc(p: int) -> int:
    return min(2, p + 1)


def step(s: S, ev: str) -> dict[str, S]:
    """Model transition: allowed outcome kind -> next state."""
    closed = s.conn == "closed"
    same = s
    if ev in ("agent_read", "agent_state"):
        return {"data": same}
    if ev == "agent_map":  # a route query can name a room that is unknown or unreachable
        return {"data": same, "error": same}
    if ev == "room_info":
        return {"error": same} if closed else {"sent": s.with_(conn="in_world")}
    if ev == "remote_close":
        return {"error": same} if closed else {"sent": s.with_(conn="closed")}
    if ev == "human_send":
        return {"error": same} if closed else {"sent": same}
    if ev == "agent_act":
        if closed:
            return {"error": same}
        if s.mode == "advise":
            return {"proposed": s.with_(pending=_inc(s.pending)), "error": same}
        # auto: sent, refused by the guard, or gated to a human when copied from game text
        return {"error": same} if closed else {"sent": same, "error": same, "proposed": s.with_(pending=_inc(s.pending))}
    if ev == "agent_go":
        if s.conn != "in_world":
            return {"error": same}
        if s.mode == "advise":
            # route proposal; error when nothing to walk to; walked when already there
            return {"proposed": s.with_(pending=_inc(s.pending)), "error": same, "walked": same}
        return {"walked": same, "error": same}
    if ev == "approve":
        if s.pending == 0:
            return {"error": same}
        nxt = s.with_(pending=0 if s.pending == 1 else 1)
        if closed:
            return {"error": nxt}
        # pending=2 abstracts ">=2": after one approve it may be 1 or still >=2
        outs = {"sent": nxt, "walked": nxt, "error": nxt}
        return outs
    if ev == "reject":
        return {"rejected": s.with_(pending=0)}
    raise ValueError(f"unknown event {ev!r}")


def initial(mode: str) -> S:
    return S("prelogin", mode, 0)


def reachable() -> tuple[set[S], set[tuple[S, str]]]:
    """All abstract states and (state, event) transitions reachable from both initial states."""
    seen: set[S] = set()
    edges: set[tuple[S, str]] = set()
    q = deque(initial(m) for m in MODES)
    while q:
        s = q.popleft()
        if s in seen:
            continue
        seen.add(s)
        for ev in EVENTS:
            edges.add((s, ev))
            q.extend(step(s, ev).values())
    return seen, edges


def outcome(resp: dict[str, Any]) -> str:
    """Classify a Hub response into a model outcome kind."""
    if "error" in resp:
        return "error"
    if resp.get("proposed"):
        return "proposed"
    if resp.get("arrived") or resp.get("stopped"):
        return "walked"
    if resp.get("sent"):
        return "sent"
    if "rejected" in resp:
        return "rejected"
    return "data"
