import asyncio

import pytest

import fakemud
from mudderd.daemon import Hub
from mudderd.mapper import Mapper
from mudderd.session import MudSession


def room(num, name, exits):
    return {"num": num, "name": name, "area": "T", "exits": exits}


def test_learn_route_and_frontier(tmp_path):
    m = Mapper(tmp_path / "m.sqlite")
    m.observe(room(1, "Square", {"n": 2, "e": 4}))
    m.observe(room(2, "Forest", {"s": 1, "n": 3}))
    d = m.describe(2)
    assert d["rooms_known"] == 4 and d["rooms_visited"] == 2
    assert d["here"]["exits"]["s"] == {"to": 1, "name": "Square", "visited": True}
    assert d["nearest_unexplored"][0] == {"num": 3, "steps": ["n"]}
    assert m.route(2, "Square")["steps"] == ["s"]
    assert m.route(2, 4)["steps"] == ["s", "e"]
    assert m.route(2, "unexplored")["steps"] == ["n"]
    assert "error" in m.route(2, "Nowhere")
    m.observe(room(2, "Forest", {"s": 1, "n": 3}))  # same room again: no extra visit
    assert m.room(2)["visits"] == 1


async def test_go_walks_and_stops(tmp_path):
    srv = await fakemud.start(0, [])
    s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.15)
    hub = Hub(s, "auto", "t", Mapper(tmp_path / "m.sqlite"))
    await s.connect()
    try:
        await s.wait_for("name", timeout=5)
        await s.send("tester")
        assert await s.wait_room(0)
        r = await hub.handle({"op": "go", "target": "unexplored"})  # square -> forest
        assert r.get("arrived"), r
        r = await hub.handle({"op": "go", "target": "unexplored"})  # forest -> well
        assert r.get("arrived") and r["room"]["name"] == "Old Well", r
        r = await hub.handle({"op": "go", "target": "Square"})
        assert r["steps"] == ["w", "s"] and r["room"]["num"] == 1, r
        # map lies about an exit: go must stop and say why
        hub.mapper.db.execute("INSERT OR REPLACE INTO exits VALUES (1, 'x', 3)")
        r = await hub.handle({"op": "go", "target": "3"})
        assert r.get("stopped") and r["failed_step"] == "x", r
    finally:
        await s.close()
        srv.close()


async def test_advise_go_is_one_proposal(tmp_path):
    srv = await fakemud.start(0, [])
    s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.15)
    hub = Hub(s, "advise", "t", Mapper(tmp_path / "m.sqlite"))
    await s.connect()
    try:
        await s.wait_for("name", timeout=5)
        await s.send("tester")
        assert await s.wait_room(0)
        r = await hub.handle({"op": "go", "target": "unexplored"})
        assert r["proposed"] and r["steps"] == ["n"]
        assert s.summary()["room"]["num"] == 1  # nothing moved yet
        r = await hub.handle({"op": "approve"})
        assert r.get("arrived"), r
    finally:
        await s.close()
        srv.close()
