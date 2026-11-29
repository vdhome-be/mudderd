"""`mud` command line: start/stop a session, read, act, and the human watch/approve console."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import subprocess
import sys
import threading
import time
from typing import Any

from .control import NoSession, call, load
from .paths import log_path, session_file
from .policy import PolicyError, resolve_mode

HUMAN_ONLY = "this is a human-only command and needs an interactive terminal (stdin is not a TTY)."


def _stdin_is_console() -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    # On Windows NUL is a character device and passes isatty(); a real console has a console mode.
    import ctypes
    import msvcrt

    mode = ctypes.c_uint32()
    handle = msvcrt.get_osfhandle(sys.stdin.fileno())
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))


def _require_human() -> None:
    if not _stdin_is_console() and os.environ.get("MUDDER_ASSUME_HUMAN") != "1":
        sys.exit(f"refused: {HUMAN_ONLY} Run it yourself in a terminal, or approve in `mud watch`.")


def _safe(text: Any) -> str:
    """Render untrusted text for a terminal: control and escape characters shown, never executed."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in str(text))


def _out(data: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False))
    elif "lines" in data:
        for ln in data["lines"]:
            prefix = {"in": "> ", "sys": "# "}.get(ln["kind"], "")
            print(prefix + _safe(ln["text"]))
        if data.get("dropped"):
            print(f"# ({data['dropped']} older lines not shown)")
        print(f"# last_seq={data['last_seq']} connected={data['connected']}")
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


def cmd_start(a: argparse.Namespace) -> None:
    try:
        mode = resolve_mode(a.host, a.mode)
    except PolicyError as exc:
        sys.exit(f"refused: {exc}")
    f = session_file(a.name)
    if f.exists():
        try:
            call(a.name, "state", timeout=3)
            sys.exit(f"session {a.name!r} is already running; `mud stop` first or use --name.")
        except NoSession:
            f.unlink(missing_ok=True)
    err = f.with_suffix(".err")
    err.unlink(missing_ok=True)
    argv = [sys.executable, "-m", "mudderd.daemon", "--name", a.name, "--host", a.host, "--port", str(a.port), "--mode", mode]
    kw: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(argv, **kw)
    deadline = time.time() + 20
    while time.time() < deadline:
        if f.exists():
            print(f"started {a.name!r}: {a.host}:{a.port} mode={mode} log={log_path(a.name)}")
            return
        if err.exists():
            sys.exit(f"daemon failed: {err.read_text().strip()}")
        time.sleep(0.2)
    sys.exit("daemon did not come up within 20s; check the host and port.")


def cmd_watch(a: argparse.Namespace) -> None:
    """Human console: shows the MUD stream and agent proposals; type to play or approve."""
    _require_human()
    info = load(a.name)
    print(f"# watching {a.name!r} {info['host']}:{info['mud_port']} mode={info['mode']}")
    print("# keys: y [id] approve (default: the last proposal shown) | n [id] reject (default all) | /p list | /q quit | else: sent to MUD")
    stop = threading.Event()
    seen_pending: set[int] = set()
    last_shown: list[int] = []

    def pump() -> None:
        since = max(0, call(a.name, "read", since=0, limit=1)["last_seq"] - 30)
        while not stop.is_set():
            try:
                r = call(a.name, "read", since=since, wait=1.0, limit=200)
                for ln in r["lines"]:
                    prefix = {"in": "> ", "sys": "# "}.get(ln["kind"], "")
                    print(prefix + _safe(ln["text"]))
                since = r["last_seq"]
                for p in call(a.name, "pending")["pending"]:
                    if p["id"] not in seen_pending:
                        seen_pending.add(p["id"])
                        why = f"  ({_safe(p['reason'])})" if p["reason"] else ""
                        print(f"## AGENT PROPOSES [{p['id']}]: {_safe(p['cmd'])}{why}   -> y {p['id']} / n {p['id']}")
                        last_shown[:] = [p["id"]]
            except NoSession as exc:
                print(f"# {exc}")
                stop.set()

    t = threading.Thread(target=pump, daemon=True)
    t.start()
    try:
        while not stop.is_set():
            line = input()
            word, _, rest = line.strip().partition(" ")
            if word == "/q":
                break
            if word == "/p":
                _out(call(a.name, "pending"), False)
            elif word == "y":
                # approve exactly what was shown, never "whatever is newest now"
                target = rest or (str(last_shown[0]) if last_shown else None)
                if target is None:
                    print("# nothing shown to approve")
                    continue
                r = call(a.name, "approve", id=target)
                if "error" in r:
                    print(f"# {r['error']}")
            elif word == "n":
                call(a.name, "reject", id=rest or None)
            else:
                call(a.name, "send", cmd=line)
    except (EOFError, KeyboardInterrupt):
        pass
    stop.set()


def cmd_monitor(a: argparse.Namespace) -> None:
    """Watch what the agent is doing at a chosen detail level (read-only, any adapter)."""
    from .monitor import LEVELS, render_event, render_summary, visible

    level = a.level
    if a.file:  # replay a finished or running session from its events file, no daemon needed
        with open(a.file, encoding="utf-8") as f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if visible(ev, level):
                    print(json.dumps(ev) if a.json else render_event(ev, _safe))
        return
    if level == "summary":
        last = ""
        while True:
            line = render_summary(call(a.name, "stats"))
            if a.json:
                print(json.dumps(call(a.name, "stats")))
            elif line != last:
                print(line, flush=True)
                last = line
            if a.once:
                return
            time.sleep(1.0)
    since_ev = max(0, call(a.name, "events", since=0, limit=1)["last_id"] - a.backlog)
    since_ln = max(0, call(a.name, "read", since=0, limit=1)["last_seq"] - (a.backlog if level != "actions" else 0))
    print(f"# monitor {a.name!r} level={level} ({', '.join(LEVELS)})", flush=True)
    while True:
        r = call(a.name, "events", since=since_ev, limit=500, polls=(level == "debug"))
        since_ev = r["last_id"]
        items = [(ev["t"], 0, ev) for ev in r["events"] if visible(ev, level)]
        if LEVELS.index(level) >= 2:  # full: interleave game text
            lr = call(a.name, "read", since=since_ln, limit=500)
            since_ln = lr["last_seq"]
            items += [(ln["t"], 1, ln) for ln in lr["lines"] if ln["kind"] == "out"]
        for _t, typ, it in sorted(items, key=lambda x: (x[0], x[1])):
            if a.json:
                print(json.dumps(it))
            elif typ == 0:
                print(render_event(it, _safe))
            else:
                print("        | " + _safe(it["text"]))
        sys.stdout.flush()
        if a.once:
            return
        time.sleep(0.5)


def build_parser() -> argparse.ArgumentParser:
    """The whole CLI surface; also inspected by the help gate (guide.audit)."""
    from . import guide

    ap = argparse.ArgumentParser(prog="mud", description=guide.INTRO, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="Start here: uv run mud help   |   uv run mud help next")
    ap.add_argument("--name", default=os.environ.get("MUDDER_SESSION", "default"))
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd", required=False, metavar="<command>")
    _add = sub.add_parser

    def _add_with_examples(name: str, **k: Any) -> argparse.ArgumentParser:
        exs = guide.EXAMPLES.get(name)
        if exs:
            k.setdefault("epilog", "examples:\n" + "\n".join("  " + e for e in exs))
            k.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        return _add(name, parents=[common], **k)

    sub.add_parser = _add_with_examples  # type: ignore[method-assign]
    p = sub.add_parser("help", help="explainers and examples: mud help [topic|next] (start here)")
    p.add_argument("topic", nargs="?")
    p.add_argument("--audit", action="store_true", help="check that help, examples and adapters match the code")

    p = sub.add_parser("start", help="connect (human)")
    p.add_argument("host")
    p.add_argument("port", type=int)
    p.add_argument("--mode", choices=["auto", "advise"])
    sub.add_parser("stop", help="disconnect (human)")
    sub.add_parser("status", help="session info and state (tokens are never shown)")
    p = sub.add_parser("read", help="new output since a seq")
    p.add_argument("--since", type=int, default=0)
    p.add_argument("--wait", type=float, default=0.0)
    p.add_argument("--limit", type=int, default=60)
    p = sub.add_parser("wait", help="block until output matches a regex")
    p.add_argument("pattern")
    p.add_argument("--since", type=int, default=0)
    p.add_argument("--timeout", type=float, default=10.0)
    p = sub.add_parser("state", help="compact GMCP state")
    p.add_argument("--full", action="store_true")
    p = sub.add_parser("act", help="agent command (sent in auto, proposed in advise)")
    p.add_argument("command")
    p.add_argument("--reason", default="")
    p = sub.add_parser("map", help="room map: here + nearest unexplored, or a route to a target")
    p.add_argument("target", nargs="?")
    p = sub.add_parser("go", help="walk to a room num, name or 'unexplored' (agent-level)")
    p.add_argument("target")
    sub.add_parser("pending")
    p = sub.add_parser("send", help="send as human")
    p.add_argument("command", nargs="?")
    p.add_argument("--secret", action="store_true", help="prompt without echo, mask in logs")
    p.add_argument("--secret-file", help="send the first line of this file, masked in logs (e.g. a login line)")
    p = sub.add_parser("approve", help="approve a proposal (human)")
    p.add_argument("id", nargs="?")
    p = sub.add_parser("reject", help="reject proposals (human)")
    p.add_argument("id", nargs="?")
    sub.add_parser("watch", help="human console with approvals")
    sub.add_parser("tui", help="terminal co-pilot: status bar, game, proposals, events (needs the tui extra)")
    p = sub.add_parser("bench", help="playtest bench: run a model against a world on a goal, get a scored report")
    p.add_argument("action", choices=["list", "run"])
    p.add_argument("scenario", nargs="?", help="built-in name or a .toml path")
    p.add_argument("--model", default=os.environ.get("MUDDER_LLM_MODEL", "qwen3.5:4b"))
    p.add_argument("--base-url", default=os.environ.get("MUDDER_LLM_URL", "http://localhost:11434/v1"))
    p.add_argument("--api-key-env", default="MUDDER_LLM_KEY", help="name of the env var holding the key, if any")
    p.add_argument("--script", help="JSON list of tool calls: a scripted agent instead of a model")
    p.add_argument("--out", help="also write the markdown report to this file")
    p.add_argument("--runs", type=int, default=1, help="repeat the run N times and report a pass rate")
    p = sub.add_parser("doctor", help="diagnose install, sessions, maps; --fix applies safe self-heals")
    p.add_argument("--fix", action="store_true")
    sub.add_parser("canary", help="end-to-end self-test in a sandbox (exit 0 = healthy)")
    sub.add_parser("capabilities", help="what this session offers: version, mode, policy, ops")
    p = sub.add_parser("monitor", help="watch the agent: --level summary|actions|full|debug")
    p.add_argument("--level", choices=["summary", "actions", "full", "debug"], default="actions")
    p.add_argument("--once", action="store_true", help="print what is there now and exit")
    p.add_argument("--backlog", type=int, default=50, help="how many past events/lines to show first")
    p.add_argument("--file", help="replay an events .jsonl file instead of a live session")
    sub.add_parser("stats", help="counters: ops, errors, rooms, walks, reconnects, actions/min")
    sub.add_parser("version")
    return ap


def main(argv: list[str] | None = None) -> None:
    from . import guide

    ap = build_parser()
    a = ap.parse_args(argv)
    try:  # never crash on a console that cannot encode game text
        sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

    try:
        if a.cmd is None:
            print(guide.render(None))
            return
        if a.cmd == "help":
            if a.audit:
                problems = guide.audit(build_parser())
                if not guide.REPO:
                    print("note: " + guide.NOT_REPO_NOTE)
                print("\n".join(problems) if problems else "help estate OK")
                sys.exit(1 if problems else 0)
            if a.json:
                print(guide.dump_json())
            elif a.topic == "next":
                print(guide.next_steps(a.name))
            else:
                print(guide.render(a.topic))
            return
        if a.cmd == "start":
            _require_human()
            return cmd_start(a)
        if a.cmd == "bench":
            from . import bench

            if a.action == "list":
                for name, path in sorted(bench.builtin_scenarios().items()):
                    print(f"{name:20} {bench.load_scenario(str(path))['goal'][:80]}")
                return
            if not a.scenario:
                sys.exit("mud bench run needs a scenario: a built-in name (mud bench list) or a .toml path")
            sc = bench.load_scenario(a.scenario)
            if a.script:
                chat, model = bench.scripted_chat(json.loads(open(a.script, encoding="utf-8").read())), "scripted"
            else:
                from .brain import http_chat

                chat, model = http_chat(a.base_url, os.environ.get(a.api_key_env)), a.model
            if a.runs > 1:
                if a.script:
                    sys.exit("--runs needs a model: a scripted agent does the same thing every run")
                reps = []
                for i in range(a.runs):
                    print(f"run {i + 1}/{a.runs}")
                    reps.append(bench.run(sc, chat, model, log=print))
                rep = bench.aggregate(reps)
                md = bench.markdown_runs(rep)
                ok = rep["passed_runs"] == rep["runs"]
            else:
                rep = bench.run(sc, chat, model, log=print)
                md = bench.markdown(rep)
                ok = rep["passed"]
            if a.out:
                open(a.out, "w", encoding="utf-8").write(md)
            print(json.dumps(rep) if a.json else md)
            sys.exit(0 if ok else 1)
        if a.cmd == "tui":
            _require_human()
            try:
                from . import tui
            except ImportError:
                sys.exit("mud tui needs the tui extra: pip install \"mudderd[tui]\" (checkout: uv sync --extra tui)")
            return tui.run(a.name)
        if a.cmd == "watch":
            return cmd_watch(a)
        if a.cmd == "version":
            from . import __version__

            return print(__version__)
        if a.cmd == "doctor":
            from . import doctor

            res = doctor.run(fix=a.fix)
            print(json.dumps(res) if a.json else doctor.render(res))
            sys.exit(1 if any(r["status"] == "fail" for r in res) else 0)
        if a.cmd == "canary":
            import asyncio

            from . import canary

            rep = asyncio.run(canary.run())
            print(json.dumps(rep) if a.json else canary.render(rep))
            sys.exit(0 if rep["ok"] else 1)
        if a.cmd == "monitor":
            try:
                return cmd_monitor(a)
            except KeyboardInterrupt:
                return
        if a.cmd == "stats":
            return _out(call(a.name, "stats"), a.json)
        if a.cmd == "capabilities":
            return _out(call(a.name, "capabilities"), a.json)
        if a.cmd == "status":
            info = load(a.name)
            for k in ("token", "agent_token", "human_token"):
                info.pop(k, None)
            return _out({**info, **call(a.name, "state")}, a.json)
        if a.cmd == "read":
            return _out(call(a.name, "read", since=a.since, wait=a.wait, limit=a.limit), a.json)
        if a.cmd == "wait":
            r = call(a.name, "wait", timeout=a.timeout + 10, prefer_human=True,
                     pattern=a.pattern, since=a.since, wait_s=a.timeout)
            _out(r, a.json)
            if not r.get("match"):
                sys.exit(1)
            return
        if a.cmd == "state":
            return _out(call(a.name, "state", full=a.full), a.json)
        if a.cmd == "act":
            return _out(call(a.name, "act", cmd=a.command, reason=a.reason), a.json)
        if a.cmd == "map":
            return _out(call(a.name, "map", target=a.target), a.json)
        if a.cmd == "go":
            return _out(call(a.name, "go", target=a.target), a.json)
        if a.cmd == "pending":
            return _out(call(a.name, "pending"), a.json)
        # human-only below
        _require_human()
        if a.cmd == "send":
            if a.secret_file:
                line = open(a.secret_file, encoding="utf-8").readline().rstrip("\r\n")
                return _out(call(a.name, "send", cmd=line, secret=True), a.json)
            if a.secret:
                return _out(call(a.name, "send", cmd=getpass.getpass("secret: "), secret=True), a.json)
            if not a.command:
                sys.exit("send needs a command (or --secret)")
            return _out(call(a.name, "send", cmd=a.command), a.json)
        if a.cmd == "approve":
            return _out(call(a.name, "approve", id=a.id), a.json)
        if a.cmd == "reject":
            return _out(call(a.name, "reject", id=a.id), a.json)
        if a.cmd == "stop":
            return _out(call(a.name, "stop"), a.json)
    except NoSession as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
