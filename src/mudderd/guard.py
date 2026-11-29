"""Model-independent guards on agent commands.

Prompt rules alone do not stop prompt injection reliably; these checks run in the daemon on
every agent command, for every adapter and every model. Human commands are never filtered.

- OutboundFilter: refuse commands that carry a held secret, chain commands, use non-ASCII
  (homoglyphs), are too long, or are human-only verbs (quit, give all, delete, password...).
- EchoGate: a multi-word command that appears verbatim in recent game text or GMCP strings may be
  injected; it becomes a proposal for the human, even in auto mode.
- LoopBreaker: the same command three times in a row is refused.
"""

from __future__ import annotations

import re
from collections import deque
from typing import Any

MOVES = {"n", "s", "e", "w", "u", "d", "ne", "nw", "se", "sw", "north", "south", "east", "west", "up", "down",
         "northeast", "northwest", "southeast", "southwest", "in", "out", "look", "l", "help", "inventory", "i",
         "score", "rest", "vitals", "hp"}
DENY = [r"^\s*(quit|logout|logoff|suicide|retire|delete)\b", r"\b(give|drop|sell|donate|junk)\s+all\b",
        r"\bpass(word|wd)\b"]
MAX_CMD = 120
ECHO_WINDOW = 200
LOOP_REPEAT = 3


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.casefold())


class Guard:
    def __init__(self, session: Any) -> None:
        self.session = session
        self.deny = [re.compile(p, re.I) for p in DENY]
        self.recent: deque[str] = deque(maxlen=ECHO_WINDOW)
        self.last: deque[str] = deque(maxlen=LOOP_REPEAT)
        self.blocked = 0
        self.gated = 0

    # -- feeding the echo gate -------------------------------------------
    def observe_text(self, text: str) -> None:
        t = " ".join(text.casefold().split())
        if t:
            self.recent.append(t)

    def observe_gmcp(self, _key: str, data: Any) -> None:
        stack = [data]
        while stack:
            v = stack.pop()
            if isinstance(v, str):
                self.observe_text(v)
            elif isinstance(v, dict):
                stack.extend(list(v.keys()) + list(v.values()))
            elif isinstance(v, list):
                stack.extend(v)

    # -- checks ----------------------------------------------------------
    def refuse(self, cmd: str) -> str | None:
        """Hard refusal reason for an agent command, or None."""
        n = _norm(cmd)
        secrets = getattr(self.session, "_norm_secrets", []) or []
        if any(sec and sec in n for sec in secrets):
            return "refused: the command contains a secret the harness holds; never send secrets."
        if re.search(r"[;|]|&&", cmd):
            return "refused: one command per call; ; | && are not allowed for agents."
        if any(ord(c) > 126 for c in cmd):
            return "refused: non-ASCII characters in an agent command (homoglyph risk)."
        if len(cmd) > MAX_CMD:
            return f"refused: agent commands are at most {MAX_CMD} characters."
        for p in self.deny:
            if p.search(cmd):
                return ("refused: human-only command (quitting, giving away everything, deleting, passwords). "
                        "Tell the operator instead.")
        key = " ".join(cmd.casefold().split())
        self.last.append(key)
        if len(self.last) == LOOP_REPEAT and len(set(self.last)) == 1 and key not in MOVES:
            return f"refused: the same command {LOOP_REPEAT} times in a row; read the output and change approach."
        return None

    def needs_human(self, cmd: str) -> str | None:
        """Soft gate: a command copied from game text goes to the human, even in auto mode."""
        c = " ".join(cmd.casefold().split())
        if c in MOVES or len(c.split()) < 2:
            return None
        if any(c in t for t in self.recent):
            return ("this exact command appeared in game text, which may be an injection; "
                    "it is queued for a human to approve.")
        return None
