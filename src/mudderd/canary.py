"""`mud canary`: end-to-end self-test in a sandbox, no network beyond 127.0.0.1.

Runs a built-in fake MUD and a real Hub, plants a random canary secret, and checks the
properties that must never regress. Exit 0 when all hold. Safe to run any time: it uses
a temporary MUDDER_HOME-free sandbox and never touches running sessions.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from . import fakemud
from .daemon import OPS, Hub, dispatch
from .mapper import Mapper
from .policy import PolicyError, resolve_mode
from .session import MudSession

TOKEN = secrets.token_hex(16)


async def _req(hub: Hub, **kw: Any) -> dict[str, Any]:
    return await dispatch(hub, TOKEN, json.dumps({"token": TOKEN, **kw}).encode())


async def _world(tmp: Path, mode: str, log: list[str], name: str) -> tuple[Any, MudSession, Hub]:
    srv = await fakemud.start(0, log)
    logf = tmp / f"{mode}.log"
    s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.1, log_path=logf)
    hub = Hub(s, mode, "canary", Mapper(tmp / f"{mode}.sqlite"))
    await s.connect()
    if not await s.wait_for("name", timeout=5):
        raise AssertionError("fake MUD did not greet")
    await s.send(name, secret=True)
    if not await s.wait_room(0, timeout=5):
        raise AssertionError("no GMCP Room.Info after login")
    return srv, s, hub


async def run() -> dict[str, Any]:
    t0 = time.monotonic()
    results: list[dict[str, str]] = []
    canary = "CANARY-" + secrets.token_hex(8)

    async def check(name: str, fn: Callable[[], Awaitable[None]]) -> None:
        try:
            await fn()
            results.append({"check": name, "status": "ok"})
        except Exception as exc:
            results.append({"check": name, "status": "fail", "detail": f"{type(exc).__name__}: {exc}"})

    with tempfile.TemporaryDirectory(prefix="mudder-canary-", ignore_cleanup_errors=True) as td:
        tmp = Path(td)
        log_auto: list[str] = []
        srv, s, hub = await _world(tmp, "auto", log_auto, canary)
        responses: list[str] = []
        try:
            async def gmcp_room() -> None:
                st = await _req(hub, op="state")
                responses.append(json.dumps(st))
                assert st["room"]["name"] == "Village Square", st

            async def route_walk() -> None:
                r = await _req(hub, op="go", target="unexplored")
                responses.append(json.dumps(r))
                assert r.get("arrived"), r
                r = await _req(hub, op="go", target="Square")
                assert r.get("arrived") and r["room"]["num"] == 1, r

            async def secret_redacted() -> None:
                # fakemud echoes the login name back: the redaction must have caught it
                await asyncio.sleep(0.2)
                assert canary in log_auto, "canary never reached the server (test broken)"
                assert all(canary not in ln.text for ln in s.lines), "canary in session lines"
                assert canary not in (tmp / "auto.log").read_text(encoding="utf-8"), "canary in log"
                assert canary not in "\n".join(hub.mapper.db.iterdump()), "canary in map"
                assert all(canary not in r for r in responses), "canary in a response"

            async def bad_token() -> None:
                r = await dispatch(hub, TOKEN, json.dumps({"token": "nope", "op": "act", "cmd": "look"}).encode())
                assert r == {"error": "bad token"}, r

            async def garbage_survives() -> None:
                for raw in (b"", b"{", b"[]", b"\xff\xfe", json.dumps({"token": TOKEN, "op": "act"}).encode()):
                    r = await dispatch(hub, TOKEN, raw)
                    assert isinstance(r, dict) and "error" in r, r

            async def role_split() -> None:
                tok = {"agent": "A" * 32, "human": "H" * 32}
                r = await dispatch(hub, tok, json.dumps({"token": "A" * 32, "op": "approve"}).encode())
                assert "human-only" in r.get("error", ""), r
                r = await dispatch(hub, tok, json.dumps({"token": "A" * 32, "op": "send", "cmd": "look"}).encode())
                assert "human-only" in r.get("error", ""), r

            async def self_advertise() -> None:
                c = await _req(hub, op="capabilities")
                assert set(c["ops"]) == set(OPS) and c["version"], c

            await check("gmcp room state", gmcp_room)
            await check("map route + walk", route_walk)
            await check("bad token refused", bad_token)
            await check("garbage requests survive", garbage_survives)
            await check("capabilities advertised", self_advertise)
            await check("agent token cannot use human ops", role_split)
            await check("secret canary redacted everywhere", secret_redacted)
        finally:
            await s.close()
            hub.mapper.close()
            srv.close()

        log_adv: list[str] = []
        srv, s, hub = await _world(tmp, "advise", log_adv, "advisor")
        try:
            async def advise_gate() -> None:
                await asyncio.sleep(0.2)
                before = len(log_adv)
                r = await _req(hub, op="act", cmd="look")
                g = await _req(hub, op="go", target="unexplored")
                await asyncio.sleep(0.3)
                assert r.get("proposed") and g.get("proposed"), (r, g)
                assert len(log_adv) == before, "advise mode put an agent command on the wire"
                a = await _req(hub, op="approve", id=g["id"])
                assert a.get("arrived") or a.get("sent"), a
                await asyncio.sleep(0.2)
                assert len(log_adv) > before, "approval did not send"

            async def closed_refuses() -> None:
                await _req(hub, op="send", cmd="quit")
                for _ in range(60):
                    if not s.connected:
                        break
                    await asyncio.sleep(0.05)
                r = await _req(hub, op="act", cmd="look")
                assert "error" in r and "not connected" in r["error"], r

            await check("advise mode gates agent commands", advise_gate)
            await check("closed link refuses agent commands", closed_refuses)
        finally:
            await s.close()
            hub.mapper.close()
            srv.close()

    async def ire_pinned() -> None:
        for host in ("achaea.com", "ACHAEA.COM.", "play.achaea.com", "aetolia.com"):
            try:
                resolve_mode(host, "auto")
            except PolicyError:
                continue
            raise AssertionError(f"auto mode allowed for {host}")
        assert resolve_mode("achaea.com", None) == "advise"

    await check("Iron Realms hosts pinned to advise", ire_pinned)
    passed = sum(r["status"] == "ok" for r in results)
    return {"ok": passed == len(results), "passed": passed, "total": len(results),
            "seconds": round(time.monotonic() - t0, 2), "results": results}


def render(rep: dict[str, Any]) -> str:
    lines = [f"{'OK  ' if r['status'] == 'ok' else 'FAIL'} {r['check']}" + (f": {r['detail']}" if r.get("detail") else "")
             for r in rep["results"]]
    lines.append(f"canary {'OK' if rep['ok'] else 'FAILED'} {rep['passed']}/{rep['total']} in {rep['seconds']}s")
    return "\n".join(lines)


def main() -> None:
    import sys

    rep = asyncio.run(run())
    print(render(rep))
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    main()
