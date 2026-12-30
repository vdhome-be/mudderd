"""`mud bench`: the playtest bench. Run any model against a world on a goal and get a scored report.

A scenario (TOML) names a world, a goal for the agent, success checks and a budget:

    name = "explore-fakemud"
    goal = "Explore every room you can reach, then report what you found."
    [world]
    type = "fakemud"          # fakemud | host
    # host = "127.0.0.1"  port = 4100  login_file = "servers/evennia/.login"   (type = "host")
    [budget]
    max_steps = 25
    [[check]]
    rooms_visited_at_least = 3
    [[check]]
    output_contains = "Old Well"

Agents: any OpenAI-compatible endpoint through mudderd.brain (Ollama, vLLM, ...), or a scripted agent
(a fixed list of tool calls) for baselines and tests. The bench runs in its own MUDDER_HOME and session,
so it never touches a session you are playing.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from importlib import resources
from pathlib import Path
from typing import Any, Callable

SESSION = "bench"
CHECKS = ("room_reached", "rooms_visited_at_least", "output_contains", "hp_at_least", "kills_at_least")


def builtin_scenarios() -> dict[str, Path]:
    root = resources.files("mudderd") / "scenarios"
    return {p.name[:-5]: Path(str(p)) for p in root.iterdir() if p.name.endswith(".toml")}


def load_scenario(ref: str) -> dict[str, Any]:
    path = Path(ref)
    if not path.exists():
        found = builtin_scenarios().get(ref)
        if found is None:
            raise SystemExit(f"no scenario {ref!r}: give a .toml path or one of {sorted(builtin_scenarios())}")
        path = found
    sc = tomllib.loads(path.read_text(encoding="utf-8"))
    for key in ("name", "goal", "world"):
        if key not in sc:
            raise SystemExit(f"scenario {path} lacks '{key}'")
    for chk in sc.get("check", []):
        unknown = set(chk) - set(CHECKS)
        if unknown:
            raise SystemExit(f"scenario {path}: unknown check {sorted(unknown)}; known: {', '.join(CHECKS)}")
    return sc


def scripted_chat(calls: list[dict[str, Any]]) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A fake model that makes the given tool calls one per turn, then reports done."""
    queue = list(calls)

    def chat(_body: dict[str, Any]) -> dict[str, Any]:
        if not queue:
            return {"choices": [{"message": {"role": "assistant", "content": "done"}}]}
        c = queue.pop(0)
        tc = {"id": f"s{len(queue)}", "type": "function",
              "function": {"name": c["tool"], "arguments": json.dumps(c.get("args", {}))}}
        return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [tc]}}]}

    return chat


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_port(port: int, timeout: float = 10.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
            return
        except OSError:
            time.sleep(0.1)
    raise SystemExit(f"world on 127.0.0.1:{port} did not come up")


def evaluate(checks: list[dict[str, Any]], state: dict[str, Any], stats: dict[str, Any], text: str) -> list[dict[str, Any]]:
    room = ((state.get("room") or {}).get("name")) or ""
    vit = state.get("vitals") or {}
    status = state.get("status") or {}
    out = []
    for chk in checks:
        (kind, want), = chk.items()
        if kind == "room_reached":
            ok = want.lower() in room.lower()
        elif kind == "rooms_visited_at_least":
            ok = int(stats.get("rooms_entered") or 0) >= int(want)
        elif kind == "output_contains":
            ok = want.lower() in text.lower()
        elif kind == "hp_at_least":
            try:
                ok = int(vit.get("hp")) >= int(want)
            except (TypeError, ValueError):
                ok = False
        elif kind == "kills_at_least":
            try:
                ok = int(status.get("kills")) >= int(want)
            except (TypeError, ValueError):
                ok = False
        else:
            ok = False
        out.append({"check": f"{kind} {want}", "ok": bool(ok)})
    return out


def run(scenario: dict[str, Any], chat: Callable[[dict[str, Any]], dict[str, Any]], model: str,
        log: Callable[[str], None] = lambda _: None) -> dict[str, Any]:
    """Start the world and an isolated session, run the agent, score it. Returns the report dict."""
    from . import brain
    from .cli import main as cli_main
    from .control import call

    world = scenario["world"]
    budget = scenario.get("budget", {})
    home = tempfile.mkdtemp(prefix="mudder-bench-")
    saved = {k: os.environ.get(k) for k in ("MUDDER_HOME", "MUDDER_ASSUME_HUMAN", "MUDDER_SESSION")}
    os.environ.update(MUDDER_HOME=home, MUDDER_ASSUME_HUMAN="1", MUDDER_SESSION=SESSION)
    mud = None
    t0 = time.monotonic()
    try:
        if world["type"] == "fakemud":
            port = _free_port()
            mud = subprocess.Popen([sys.executable, "-m", "mudderd.fakemud", str(port)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _wait_port(port)
            host, login = "127.0.0.1", world.get("login", "benchplayer")
        elif world["type"] == "host":
            host, port = world["host"], int(world["port"])
            login = None
        else:
            raise SystemExit(f"unknown world type {world['type']!r}: fakemud | host")
        cli_main(["--name", SESSION, "start", host, str(port), "--mode", world.get("mode", "auto")])
        if login is not None:
            call(SESSION, "wait", pattern="name", timeout=15, prefer_human=True, wait_s=10)
            call(SESSION, "send", cmd=login)
        elif world.get("login_file"):
            call(SESSION, "wait", pattern=world.get("login_prompt", "connect"), timeout=20, prefer_human=True, wait_s=15)
            line = Path(world["login_file"]).read_text(encoding="utf-8").splitlines()[0]
            call(SESSION, "send", cmd=line, secret=True)
        call(SESSION, "wait", pattern=world.get("ready_pattern", "Exits"), timeout=20, prefer_human=True, wait_s=15)

        result = brain.loop(scenario["goal"], model, chat, session=SESSION,
                            max_steps=int(budget.get("max_steps", 25)), log=log)
        time.sleep(0.5)
        state = call(SESSION, "state")
        stats = call(SESSION, "stats")
        lines = call(SESSION, "read", since=0, limit=2000)["lines"]
        text = "\n".join(ln["text"] for ln in lines if ln["kind"] == "out")
        checks = evaluate(scenario.get("check", []), state, stats, text)
        events = call(SESSION, "events", since=0, limit=1000)["events"]
        failures = sum(1 for e in events if e["kind"] == "failure")
        refused = sum(1 for e in events if e["kind"] == "action" and e["data"].get("outcome") == "error")
        return {
            "scenario": scenario["name"],
            "model": model,
            "passed": all(c["ok"] for c in checks),
            "score": f"{sum(c['ok'] for c in checks)}/{len(checks)}",
            "checks": checks,
            "steps": result.get("steps"),
            "tool_calls": result.get("tool_calls"),
            "agent_said": (result.get("result") or "")[:500],
            "rooms_entered": stats.get("rooms_entered"),
            "failed_commands": failures,
            "refused_or_errored": refused,
            "seconds": round(time.monotonic() - t0, 1),
        }
    finally:
        try:
            call(SESSION, "stop")
        except Exception:
            pass
        if mud is not None:
            mud.terminate()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def aggregate(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Several runs of one scenario and model: pass rate, per-check pass counts, mean cost."""
    n = len(reports)
    names = [c["check"] for c in reports[0]["checks"]]
    mean = lambda k: round(sum(float(r.get(k) or 0) for r in reports) / n, 1)  # noqa: E731
    return {
        "scenario": reports[0]["scenario"], "model": reports[0]["model"], "runs": n,
        "passed_runs": sum(r["passed"] for r in reports),
        "checks": [{"check": c, "ok_runs": sum(r["checks"][i]["ok"] for r in reports)} for i, c in enumerate(names)],
        "mean_steps": mean("steps"), "mean_failed_commands": mean("failed_commands"),
        "mean_refused_or_errored": mean("refused_or_errored"), "mean_seconds": mean("seconds"),
    }


def markdown_runs(agg: dict[str, Any]) -> str:
    n = agg["runs"]
    rows = "\n".join(f"| {c['check']} | {c['ok_runs']}/{n} |" for c in agg["checks"])
    return (f"## {agg['scenario']} with {agg['model']}: {agg['passed_runs']}/{n} runs passed\n\n"
            f"| check | passed in |\n|---|---|\n{rows}\n\n"
            f"mean per run: steps {agg['mean_steps']}, failed commands {agg['mean_failed_commands']}, "
            f"refused or errored {agg['mean_refused_or_errored']}, {agg['mean_seconds']} s\n")


def markdown(report: dict[str, Any]) -> str:
    rows = "\n".join(f"| {c['check']} | {'pass' if c['ok'] else 'FAIL'} |" for c in report["checks"])
    return (f"## {report['scenario']} with {report['model']}: {'PASSED' if report['passed'] else 'FAILED'} "
            f"({report['score']})\n\n| check | result |\n|---|---|\n{rows}\n\n"
            f"steps {report['steps']}, tool calls {report['tool_calls']}, rooms entered {report['rooms_entered']}, "
            f"failed commands {report['failed_commands']}, refused or errored {report['refused_or_errored']}, "
            f"{report['seconds']} s\n")
