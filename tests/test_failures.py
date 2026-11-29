# SPDX-License-Identifier: EUPL-1.2
"""Failed-action memory against the fake MUD: record, warn, refuse, forget, show."""

import asyncio
import json

import fakemud
from mudderd.daemon import Hub, dispatch
from mudderd.failures import FailureMemory, failure_line, norm
from mudderd.mapper import Mapper
from mudderd.monitor import render_event
from mudderd.session import MudSession

TOK = {"agent": "a" * 32, "human": "h" * 32}


async def _req(hub, who, **kw):
    return await dispatch(hub, TOK, json.dumps({"token": TOK[who], **kw}).encode())


async def _rig(tmp_path):
    srv = await fakemud.start(0, [])
    s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.1)
    hub = Hub(s, "auto", "f", Mapper(tmp_path / "m.sqlite"))
    await s.connect()
    await s.wait_for("name", timeout=5)
    await s.send("tester")
    await s.wait_room(0)
    return srv, s, hub


async def _settle():
    await asyncio.sleep(2.6)  # the outcome watcher reads up to 2 s of reply


def test_failure_line_patterns():
    assert failure_line(["Huh? (xyzzy)"]) == "Huh? (xyzzy)"
    assert failure_line(["100h> Huh? (xyzzy)"])  # reply on the prompt line
    assert failure_line(["", "You cannot go that way."]) == "You cannot go that way."
    assert failure_line(["There is no exit in that direction."])
    assert failure_line(["Village Square", "A dusty square."]) is None
    assert norm("  Kill   RAT ") == "kill rat"


def test_memory_store(tmp_path):
    m = Mapper(tmp_path / "m.sqlite")
    f = FailureMemory(m.db)
    assert f.record(1, "Xyzzy", "Huh?") == 1 and f.record(1, "xyzzy ", "Huh?") == 2
    assert f.count(1, "XYZZY") == 2 and f.count(2, "xyzzy") == 0
    assert f.here(1) == [{"cmd": "xyzzy", "count": 2, "said": "Huh?"}]
    f.forget(1, "xyzzy")
    assert f.count(1, "xyzzy") == 0


async def test_record_warn_refuse_and_show(tmp_path):
    srv, s, hub = await _rig(tmp_path)
    try:
        assert (await _req(hub, "agent", op="act", cmd="xyzzy"))["sent"]
        await _settle()
        assert hub.failures.count(1, "xyzzy") == 1
        await _req(hub, "agent", op="act", cmd="look")  # break the identical-command run (loop guard)
        r = await _req(hub, "agent", op="act", cmd="xyzzy")
        assert r.get("sent") and "failed here before" in r.get("warning", ""), r
        await _settle()
        await _req(hub, "agent", op="act", cmd="look")
        r = await _req(hub, "agent", op="act", cmd="xyzzy")
        assert "already failed 2 times" in r.get("error", ""), r

        st = await _req(hub, "agent", op="state")
        assert st["failed_here"][0]["cmd"] == "xyzzy" and st["failed_here"][0]["count"] == 2

        evs = (await _req(hub, "agent", op="events", since=0))["events"]
        fails = [e for e in evs if e["kind"] == "failure"]
        assert fails and "failed: xyzzy" in render_event(fails[-1])

        # a blocked exit is a failure too, and it is per room
        await _req(hub, "agent", op="act", cmd="w")
        await _settle()
        assert hub.failures.count(1, "w") == 1
        await _req(hub, "agent", op="act", cmd="n")
        await _settle()
        assert hub.failures.count(2, "xyzzy") == 0  # another room knows nothing of it
    finally:
        await s.close()
        srv.close()


async def test_a_command_that_works_is_forgotten(tmp_path):
    srv, s, hub = await _rig(tmp_path)
    try:
        hub.failures.record(1, "look", "Huh?")  # pretend it failed once
        await _req(hub, "agent", op="act", cmd="look")
        await _settle()
        assert hub.failures.count(1, "look") == 0
    finally:
        await s.close()
        srv.close()


async def test_human_sends_are_remembered_too(tmp_path):
    srv, s, hub = await _rig(tmp_path)
    try:
        await _req(hub, "human", op="send", cmd="dance wildly")
        await _settle()
        assert hub.failures.count(1, "dance wildly") == 1
        r = await _req(hub, "agent", op="act", cmd="dance wildly")
        assert "failed here before" in r.get("warning", "")
    finally:
        await s.close()
        srv.close()
