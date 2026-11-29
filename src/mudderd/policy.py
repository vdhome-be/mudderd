"""Which control mode a host may use.

auto:   the agent's commands go straight to the MUD.
advise: the agent only proposes; a human approves each command in `mud watch`.

Iron Realms games (Achaea and siblings) forbid unattended automation for gold or
experience. They are pinned to advise
and that cannot be overridden. Unknown remote hosts default to advise; localhost
defaults to auto.
"""

from __future__ import annotations

import unicodedata

IRE_DOMAINS = (
    "achaea.com",
    "aetolia.com",
    "imperian.com",
    "lusternia.com",
    "starmourn.com",
    "ironrealms.com",
)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
MODES = ("auto", "advise")


class PolicyError(ValueError):
    pass


_DOTS = {"\u3002": ".", "\uff0e": ".", "\uff61": "."}


def normalize_host(host: str) -> str:
    """Canonical ASCII host for policy checks: NFKC, no invisible chars, ideographic dots -> '.', IDNA."""
    if not isinstance(host, str):
        raise PolicyError("host must be a string")
    h = unicodedata.normalize("NFKC", host)
    h = "".join(_DOTS.get(c, c) for c in h if unicodedata.category(c) != "Cf" and not c.isspace())
    h = h.strip().rstrip(".").lower()
    try:
        h = h.encode("idna").decode("ascii") if not h.isascii() else h
    except UnicodeError as exc:
        raise PolicyError(f"invalid host {host!r}: {exc}") from exc
    return h


def is_ire(host: str) -> bool:
    try:
        h = normalize_host(host)
    except PolicyError:
        return False
    return any(h == d or h.endswith("." + d) for d in IRE_DOMAINS)


def resolve_mode(host: str, requested: str | None) -> str:
    if requested is not None and requested not in MODES:
        raise PolicyError(f"unknown mode {requested!r}; use one of {', '.join(MODES)}")
    if is_ire(host):
        if requested == "auto":
            raise PolicyError(
                f"{host} is an Iron Realms game, which does not allow automated play without the player, "
                "so auto mode is refused. "
                "Next step: start with --mode advise and approve each command in `mud watch`."
            )
        return "advise"
    if requested is None:
        return "auto" if normalize_host(host) in LOCAL_HOSTS else "advise"
    return requested


def reconnect_allowed(host: str, requested: bool | None) -> bool:
    """Self-healing reconnect: default on for localhost only, never for Iron Realms games.

    Reconnecting never logs in, but on Iron Realms games an automatic return to the
    login screen still looks like keeping a session alive, so it stays off.
    """
    if is_ire(host):
        return False
    if requested is None:
        try:
            return normalize_host(host) in LOCAL_HOSTS
        except PolicyError:
            return False
    return requested
