"""`mud doctor`: diagnose the install and every session; `--fix` applies safe self-heals.

Each check returns status ok / warn / fail, a detail, and (when not ok) the next step.
"""

from __future__ import annotations

import importlib.metadata as md
import json
import os
import shutil
import socket
import sys
from pathlib import Path
from typing import Any

from .control import NoSession, call
from .mapper import Mapper
from .paths import home

ROOT = Path(__file__).resolve().parents[2]
LOG_WARN_BYTES = 50 * 1024 * 1024


def _r(check: str, status: str, detail: str, next_step: str = "") -> dict[str, str]:
    out = {"check": check, "status": status, "detail": detail}
    if next_step:
        out["next"] = next_step
    return out


def _version(pkg: str) -> str | None:
    try:
        return md.version(pkg)
    except md.PackageNotFoundError:
        return None


def run(fix: bool = False) -> list[dict[str, str]]:
    res: list[dict[str, str]] = []
    py = sys.version_info
    res.append(_r("python", "ok" if py >= (3, 12) else "fail", sys.version.split()[0],
                  "" if py >= (3, 12) else "use Python 3.12+ (uv sync picks it)"))
    for pkg in ("telnetlib3", "mcp"):
        v = _version(pkg)
        res.append(_r(f"package {pkg}", "ok" if v else "fail", v or "missing", "" if v else "run `uv sync`"))

    h = home()
    try:
        probe = h / ".doctor-probe"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        res.append(_r("mudderd home", "ok", str(h)))
    except OSError as exc:
        res.append(_r("mudderd home", "fail", f"{h}: {exc}", "set MUDDER_HOME to a writable folder"))

    res.extend(_sessions(h, fix))
    res.extend(_maps(h, fix))
    res.extend(_logs(h))

    try:
        from . import guide
        from .cli import build_parser

        probs = guide.audit(build_parser())
        res.append(_r("help estate", "ok" if not probs else "warn",
                      "help, examples and adapters match the code" if not probs else f"{len(probs)} problems: {probs[0]}",
                      "" if not probs else "uv run mud help --audit"))
    except Exception as exc:
        res.append(_r("help estate", "warn", f"audit failed: {exc}", "uv run mud help --audit"))
    claude = shutil.which("claude")
    res.append(_r("claude CLI", "ok" if claude else "warn", claude or "not on PATH",
                  "" if claude else "install Claude Code to use the claude-code adapter (other adapters do not need it)"))
    from .guide import REPO

    if not REPO:
        res.append(_r("harness files", "ok", "skipped: not running from a clone of the repository"))
    for f in ("harness/player.md", "harness/adapters/mcp/mudder.mcp.json", "harness/adapters/claude-code/play.ps1") if REPO else ():
        ok = (ROOT / f).exists()
        res.append(_r(f"harness {f}", "ok" if ok else "warn", "present" if ok else "missing",
                      "" if ok else "restore it from git"))
    if os.environ.get("ANTHROPIC_API_KEY"):
        res.append(_r("billing", "warn", "ANTHROPIC_API_KEY is set: claude -p play runs bill the API key",
                      "unset it to bill your claude.ai subscription instead"))
    else:
        res.append(_r("billing", "ok", "no ANTHROPIC_API_KEY; claude uses your login"))
    try:
        socket.create_connection(("127.0.0.1", 4100), timeout=0.5).close()
        res.append(_r("evennia target", "ok", "127.0.0.1:4100 answering"))
    except OSError:
        res.append(_r("evennia target", "warn", "127.0.0.1:4100 not answering (optional)",
                      "cd servers/evennia; uv run python up.py"))
    return res


def _sessions(h: Path, fix: bool) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    files = sorted(p for p in h.glob("*.json"))
    if not files:
        out.append(_r("sessions", "ok", "none running"))
    for f in files:
        name = f.stem
        try:
            caps = call(name, "capabilities", timeout=3)
            st = call(name, "state", timeout=3)
        except Exception as exc:
            from .paths import lock_held

            try:
                alive = lock_held(name)
            except ValueError:
                alive = False
            if alive:
                out.append(_r(f"session {name}", "fail", f"daemon alive (lock held) but not answering: {exc}",
                              "wait and retry; if it stays stuck, end the mudderd.daemon process, then doctor --fix"))
                continue
            if fix:
                f.unlink(missing_ok=True)
                out.append(_r(f"session {name}", "ok", f"stale session file removed ({exc})"))
            else:
                out.append(_r(f"session {name}", "fail", f"not answering: {exc}",
                              "`mud doctor --fix` removes the stale file; then `mud start`"))
            continue
        if "error" in caps:
            out.append(_r(f"session {name}", "fail", caps["error"], "`mud stop` then `mud start`"))
            continue
        where = f"{caps['host']}:{caps['port']} mode={caps['mode']} v{caps['version']}"
        if not st.get("connected"):
            rc = st.get("reconnect") or {}
            nxt = "reconnecting, wait" if rc.get("enabled") and rc.get("attempts", 0) < 5 else "`mud stop` then `mud start`"
            out.append(_r(f"session {name}", "warn", f"{where}: link down", nxt))
        elif not st.get("room"):
            out.append(_r(f"session {name}", "warn", f"{where}: connected, no GMCP room yet",
                          "log in (`mud send --secret`), or the server has no GMCP Room.Info"))
        else:
            out.append(_r(f"session {name}", "ok", f"{where}: in {st['room'].get('name')}"))
    for err in sorted(h.glob("*.err")):
        text = err.read_text(encoding="utf-8", errors="replace").strip()[:200]
        if fix:
            err.unlink(missing_ok=True)
            out.append(_r(f"crash report {err.stem}", "ok", f"cleared: {text}"))
        else:
            out.append(_r(f"crash report {err.stem}", "warn", text, "read it; `mud doctor --fix` clears it"))
    return out


def _maps(h: Path, fix: bool) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for db in sorted((h / "maps").glob("*.sqlite")) if (h / "maps").exists() else []:
        try:
            m = Mapper(db)
            if fix:
                r = m.repair()
                out.append(_r(f"map {db.stem}", "ok" if r["integrity_ok"] else "fail", f"repaired: {r}"))
                continue
            ok = m.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            orphans = m.db.execute(
                "SELECT COUNT(*) FROM exits WHERE dst IS NOT NULL AND dst NOT IN (SELECT num FROM rooms)"
            ).fetchone()[0]
            rooms = m.db.execute("SELECT COUNT(*), SUM(visits > 0) FROM rooms").fetchone()
            detail = f"{rooms[0]} rooms, {rooms[1] or 0} visited"
            if not ok or orphans:
                out.append(_r(f"map {db.stem}", "warn", f"{detail}; integrity={ok} orphan_exits={orphans}",
                              "`mud doctor --fix` repairs it"))
            else:
                out.append(_r(f"map {db.stem}", "ok", detail))
        except Exception as exc:
            out.append(_r(f"map {db.stem}", "fail", f"{type(exc).__name__}: {exc}",
                          "move the file aside; the map rebuilds as you play"))
    return out


def _logs(h: Path) -> list[dict[str, str]]:
    out = []
    for log in sorted(h.glob("*.log")):
        size = log.stat().st_size
        if size > LOG_WARN_BYTES:
            out.append(_r(f"log {log.name}", "warn", f"{size // 1024 // 1024} MB", "archive or delete it"))
    return out


def render(results: list[dict[str, Any]]) -> str:
    lines = []
    for r in results:
        lines.append(f"{r['status'].upper():4} {r['check']}: {r['detail']}")
        if r.get("next"):
            lines.append(f"     next: {r['next']}")
    fails = sum(r["status"] == "fail" for r in results)
    warns = sum(r["status"] == "warn" for r in results)
    lines.append(f"{len(results)} checks, {fails} fail, {warns} warn")
    return "\n".join(lines)
