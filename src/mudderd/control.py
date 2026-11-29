"""Client side of the daemon's control port (used by the CLI and the MCP server)."""

from __future__ import annotations

import json
import socket
from typing import Any

from .paths import session_file
from .protocol import role_of


class NoSession(RuntimeError):
    pass


def load(name: str) -> dict[str, Any]:
    f = session_file(name)
    if not f.exists():
        raise NoSession(
            f"no running session {name!r}. A human starts one with `mud start <host> <port>`; "
            "the agent cannot open connections itself."
        )
    return json.loads(f.read_text(encoding="utf-8"))


def call(name: str, op: str, timeout: float = 120.0, *, agent_only: bool = False, prefer_human: bool = False,
         **args: Any) -> dict[str, Any]:
    """Send one op. Human ops use the human token; agent adapters pass agent_only=True so they never hold it."""
    info = load(name)
    if "agent_token" not in info:  # session started by an older daemon
        tok = info.get("token", "")
    elif (role_of(op) == "human" or prefer_human) and not agent_only:
        tok = info["human_token"]
    else:
        tok = info["agent_token"]
    req = {"op": op, "token": tok, **args}
    try:
        with socket.create_connection(("127.0.0.1", info["port"]), timeout=timeout) as s:
            s.sendall((json.dumps(req) + "\n").encode())
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
    except OSError as exc:
        raise NoSession(
            f"session {name!r} is not answering ({exc}). It probably died; "
            f"check ~/.mudder/{name}.err, then `mud start` again."
        ) from exc
    return json.loads(buf)
