"""MCP stdio server: the agent-facing tool surface.

Deliberately small and agent-only: no connect, no human send, no approve.
A human starts the session with `mud start` and, in advise mode, approves in `mud watch`.
"""

from __future__ import annotations

import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from .control import NoSession, call

SESSION = os.environ.get("MUDDER_SESSION", "default")

server = MCPServer(
    name="mudder",
    instructions=(
        "Play a MUD through a live session. Loop: mud_state for where you are, mud_act one command, "
        "mud_go to travel to known or unexplored rooms instead of stepping by hand, "
        "mud_read with since=<last_seq> and wait=2 to see the result. Keep last_seq between calls. "
        "In advise mode your commands are proposals a human approves; do not repeat a proposal, "
        "read until it ran or was rejected."
    ),
)


def _safe(op: str, **args: Any) -> dict[str, Any]:
    try:
        return call(SESSION, op, agent_only=True, **args)
    except NoSession as exc:
        return {"error": str(exc)}


@server.tool()
def mud_state() -> dict[str, Any]:
    """Compact game state from GMCP: room (name, exits), vitals, status, mode, pending proposals, last_seq."""
    return _safe("state")


@server.tool()
def mud_read(since: int = 0, wait: float = 2.0, limit: int = 40) -> dict[str, Any]:
    """New MUD output with seq > since. wait: seconds to block for output (0-10). Returns last_seq to pass next time."""
    return _safe("read", since=since, wait=max(0.0, min(wait, 10.0)), limit=max(1, min(limit, 200)))


@server.tool()
def mud_act(command: str, reason: str = "") -> dict[str, Any]:
    """Send ONE game command (auto mode) or propose it to the human (advise mode). reason: short why, shown to the human."""
    return _safe("act", cmd=command, reason=reason)


@server.tool()
def mud_map(target: str = "") -> dict[str, Any]:
    """Room map from GMCP. No target: current room, exits (visited or not), nearest unexplored rooms.
    With target (room number, name fragment, or 'unexplored'): the route as a list of steps."""
    return _safe("map", target=target or None)


@server.tool()
def mud_go(target: str) -> dict[str, Any]:
    """Walk to a room number, name fragment, or 'unexplored' along known exits. Stops and explains
    if a step fails (closed door, wrong room). In advise mode the route becomes one proposal."""
    return _safe("go", target=target)


from .protocol import AGENT_TOOLS, PLAYBOOK  # noqa: E402  (one tool spec for every adapter)


@server.tool()
def mud_help() -> dict[str, Any]:
    """What this harness can do right now: version, mode, policy, limits, tools, and a short playbook."""
    caps = _safe("capabilities")
    caps["tools"] = list(AGENT_TOOLS)
    caps["playbook"] = PLAYBOOK
    caps.pop("ops", None)  # the agent's surface is the tools, not the raw control ops
    return caps


@server.tool()
def mud_pending() -> dict[str, Any]:
    """Proposals still waiting for human approval (advise mode)."""
    return _safe("pending")


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
