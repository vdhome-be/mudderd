"""Simulate and walk states: random event sequences against the real Hub + fakemud,
each step checked against mudderd.model and the invariants I1-I5.

Seeds are fixed so failures reproduce; MUDDER_SIM_SEEDS / MUDDER_SIM_STEPS scale it up.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import secrets
from pathlib import Path

import pytest

import fakemud
from mudderd import model
from mudderd.daemon import Hub, dispatch
from mudderd.mapper import Mapper
from mudderd.session import MudSession

SEEDS = int(os.environ.get("MUDDER_SIM_SEEDS", "6"))
STEPS = int(os.environ.get("MUDDER_SIM_STEPS", "45"))
TOKEN = "t" * 32
AGENT_CMDS = ["look", "n", "s", "e", "w", "kill rat", "hp", "north"]
GO_TARGETS = ["unexplored", "Square", "Old Well", "1", "3", "Nowhere"]

COVERED: set[tuple[model.S, str]] = set()

# The coverage report reads what the walks collected in this process: keep them on one xdist worker, in file order.
pytestmark = pytest.mark.xdist_group("model-walk")


def abstract(s: MudSession, hub: Hub) -> model.S:
    if not s.connected:
        conn = "closed"
    elif s.gmcp.get("Room.Info"):
        conn = "in_world"
    else:
        conn = "prelogin"
    return model.S(conn, hub.mode, min(2, len(hub.pending)))


async def wait_closed(s: MudSession, timeout: float = 3.0) -> None:
    for _ in range(int(timeout / 0.05)):
        if not s.connected:
            return
        await asyncio.sleep(0.05)


async def run_event(ev: str, s: MudSession, hub: Hub, rnd: random.Random) -> dict:
    async def req(**kw):
        return await dispatch(hub, TOKEN, json.dumps({"token": TOKEN, **kw}).encode())

    if ev == "room_info":
        before = s.room_seq
        r = await req(op="send", cmd="look")
        if "error" not in r:
            await s.wait_room(before, timeout=3)
        return r
    if ev == "remote_close":
        r = await req(op="send", cmd="quit")
        await wait_closed(s)
        return r
    if ev == "human_send":
        return await req(op="send", cmd="hp")
    if ev == "agent_act":
        r = await req(op="act", cmd=rnd.choice(AGENT_CMDS), reason="sim")
        await s.read(s.seq, wait=0.3)
        return r
    if ev == "agent_go":
        return await req(op="go", target=rnd.choice(GO_TARGETS))
    if ev == "agent_read":
        since = rnd.randint(0, max(0, s.seq))
        r = await req(op="read", since=since, wait=0)
        assert all(ln["seq"] > since for ln in r["lines"]), "I3: read returned old lines"
        return r
    if ev == "agent_state":
        return await req(op="state")
    if ev == "agent_map":
        return await req(op="map", target=rnd.choice([None, *GO_TARGETS]))
    if ev == "approve":
        r = await req(op="approve")
        await s.read(s.seq, wait=0.3)
        return r
    if ev == "reject":
        return await req(op="reject")
    raise AssertionError(ev)


def check_map(m: Mapper) -> None:
    orphans = m.db.execute(
        "SELECT COUNT(*) FROM exits WHERE dst IS NOT NULL AND dst NOT IN (SELECT num FROM rooms)"
    ).fetchone()[0]
    assert orphans == 0, "I4: exit points to a room row that does not exist"
    assert m.db.execute("SELECT COUNT(*) FROM rooms WHERE visits < 0").fetchone()[0] == 0


@pytest.mark.parametrize("mode", ["auto", "advise"])
@pytest.mark.parametrize("seed", range(SEEDS))
async def test_walk_states(seed: int, mode: str, tmp_path: Path) -> None:
    rnd = random.Random(f"{seed}-{mode}")
    log: list[str] = []
    srv = await fakemud.start(0, log)
    logf = tmp_path / "session.log"
    s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.1, log_path=logf)
    hub = Hub(s, mode, "sim", Mapper(tmp_path / "map.sqlite"))
    canary = "CANARY-" + secrets.token_hex(6)
    responses: list[str] = []
    await s.connect()
    try:
        await s.wait_for("name", timeout=5)
        # The secret is sent as the login name: fakemud echoes it ("Welcome, <name>.")
        # which is exactly the hostile-echo case redaction must cover (I2).
        await s.send(canary, secret=True)
        await s.wait_room(0, timeout=3)
        last_seq = s.seq
        for _ in range(STEPS):
            state = abstract(s, hub)
            ev = rnd.choice(model.EVENTS)
            allowed = model.step(state, ev)
            if mode == "advise" and ev.startswith("agent_"):
                await asyncio.sleep(0.15)  # let earlier human sends land first
            wire_before = len(log)
            resp = await run_event(ev, s, hub, rnd)
            assert isinstance(resp, dict), "I5: non-dict response"
            responses.append(json.dumps(resp))
            kind = model.outcome(resp)
            assert kind in allowed, f"{state} --{ev}--> {kind}, model allows {sorted(allowed)}: {resp}"
            after = abstract(s, hub)
            expect = allowed[kind]
            ok_pending = after.pending == expect.pending or (
                ev == "approve" and state.pending == 2 and after.pending in (1, 2)
            )
            # a send at a login prompt may log in; a send of 'quit' is the only way to close
            ok_conn = after.conn == expect.conn or (
                state.conn == "prelogin" and after.conn == "in_world" and kind in ("sent", "walked")
            )
            assert ok_pending and ok_conn and after.mode == expect.mode, (
                f"{state} --{ev}/{kind}--> {after}, model expects {expect}"
            )
            COVERED.add((state, ev))
            if mode == "advise" and ev.startswith("agent_"):
                await asyncio.sleep(0.1)
                assert len(log) == wire_before, f"I1: agent event {ev} reached the wire in advise mode"
            assert s.seq >= last_seq, "I3: seq went backwards"
            last_seq = s.seq
            check_map(hub.mapper)
        # I2: the canary never surfaces anywhere we produce
        assert all(canary not in ln.text for ln in s.lines), "I2: canary in lines"
        assert canary not in logf.read_text(encoding="utf-8"), "I2: canary in log"
        assert all(canary not in r for r in responses), "I2: canary in a response"
        dump = "\n".join(hub.mapper.db.iterdump())
        assert canary not in dump, "I2: canary in map"
        assert canary in log, "the secret did reach the server"
    finally:
        await s.close()
        srv.close()


def test_model_coverage_report() -> None:
    """Runs last (file order): how much of the model the random walks exercised."""
    _, edges = model.reachable()
    if not COVERED:
        pytest.skip("walks did not run in this session")
    pct = 100 * len(COVERED & edges) / len(edges)
    print(f"\nmodel transitions covered: {len(COVERED & edges)}/{len(edges)} ({pct:.0f}%)")
    # 35%: since the guard, auto mode can hold gated proposals (180 transitions); random walks rarely
    # produce echo-gated commands. Deeper: MUDDER_SIM_SEEDS=40 MUDDER_SIM_STEPS=80.
    assert pct >= 35, "random walks cover too little of the model; raise MUDDER_SIM_STEPS"
