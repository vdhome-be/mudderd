import json

import fakemud
from mudderd.daemon import Hub, dispatch
from mudderd.mapper import Mapper
from mudderd.monitor import render_event, render_summary, visible
from mudderd.session import MudSession

TOK = {"agent": "a" * 32, "human": "h" * 32}


async def _req(hub, tok, **kw):
    return await dispatch(hub, TOK, json.dumps({"token": TOK[tok], **kw}).encode())


async def test_events_track_actions_rooms_vitals_and_redact(tmp_path):
    srv = await fakemud.start(0, [])
    s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.1)
    hub = Hub(s, "auto", "t", Mapper(tmp_path / "m.sqlite"))
    hub.events.path = tmp_path / "ev.jsonl"
    await s.connect()
    try:
        await s.wait_for("name", timeout=5)
        await _req(hub, "human", op="send", cmd="Sekr1tName", secret=True)
        await s.wait_room(0)
        await _req(hub, "agent", op="go", target="unexplored")
        await _req(hub, "agent", op="act", cmd="kill rat", reason="xp")
        await s.read(s.seq, wait=0.5)
        await _req(hub, "agent", op="approve")  # human-only: refused and recorded
        await _req(hub, "agent", op="state")  # a poll

        evs = (await _req(hub, "agent", op="events", since=0))["events"]
        kinds = [(e["kind"], e["what"]) for e in evs]
        assert ("action", "send") in kinds and ("action", "go") in kinds and ("action", "act") in kinds
        assert any(k == "room" and w == "Forest Edge" for k, w in kinds)
        assert any(k == "vitals" for k, _ in kinds)
        assert not any(k == "poll" for k, _ in kinds)  # polls hidden unless asked
        refused = [e for e in evs if e["what"] == "approve"]
        assert refused and refused[0]["actor"] == "agent" and refused[0]["data"]["outcome"] == "error"
        withpolls = (await _req(hub, "agent", op="events", since=0, polls=True))["events"]
        assert any(e["kind"] == "poll" and e["what"] == "state" for e in withpolls)

        st = await _req(hub, "agent", op="stats")
        assert st["rooms_entered"] >= 2 and st["walk_steps"] >= 1 and st["errors"] >= 1
        assert "Forest Edge" in render_summary(st) or "Square" in render_summary(st)

        text = (tmp_path / "ev.jsonl").read_text(encoding="utf-8")
        assert "Sekr1tName" not in text and '"cmd": "***"' in text
        assert all(json.loads(line)["kind"] != "poll" for line in text.splitlines())
    finally:
        await s.close()
        srv.close()


def test_levels_and_rendering():
    act = {"id": 1, "t": 0, "kind": "action", "actor": "agent", "what": "act",
           "data": {"cmd": "look\x1b[2K", "outcome": "sent", "reason": "orient"}}
    poll = {"id": 2, "t": 0, "kind": "poll", "actor": "agent", "what": "read", "data": {}}
    ses = {"id": 3, "t": 0, "kind": "session", "actor": "harness", "what": "started", "data": {}}
    assert visible(ses, "summary") and not visible(act, "summary")
    assert visible(act, "actions") and not visible(poll, "full") and visible(poll, "debug")
    safe = lambda s: "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in s)  # noqa: E731
    line = render_event(act, safe)
    assert "AGENT act" in line and "\x1b" not in line and "(orient)" in line
