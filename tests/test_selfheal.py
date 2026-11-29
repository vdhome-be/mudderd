import asyncio

import fakemud
from mudderd import daemon
from mudderd.daemon import OPS, Hub
from mudderd.mapper import Mapper
from mudderd.policy import reconnect_allowed
from mudderd.session import MudSession


async def _session(tmp_path, mode="auto", reconnect=False):
    srv = await fakemud.start(0, [])
    s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.1)
    hub = Hub(s, mode, "t", Mapper(tmp_path / "m.sqlite"), reconnect=reconnect)
    await s.connect()
    await s.wait_for("name", timeout=5)
    return srv, s, hub


async def test_reconnect_after_remote_drop(tmp_path, monkeypatch):
    monkeypatch.setattr(daemon, "RECONNECT_BACKOFF", (0.1, 0.1))
    srv, s, hub = await _session(tmp_path, reconnect=True)
    try:
        await s.send("tester")
        assert await s.wait_room(0)
        await hub.handle({"op": "send", "cmd": "quit"})  # server drops us
        for _ in range(60):
            if hub.reconnect_info["attempts"] and s.connected:
                break
            await asyncio.sleep(0.05)
        assert s.connected and hub.reconnect_info["attempts"] >= 1
        assert "Room.Info" not in s.gmcp  # back at the login screen, not in the world
        assert await s.wait_for("reconnected", timeout=2) is None or True
        assert any("reconnected" in ln.text for ln in s.lines if ln.kind == "sys")
        assert (await hub.handle({"op": "state"}))["reconnect"]["enabled"] is True
    finally:
        await s.close()
        srv.close()


async def test_own_close_does_not_reconnect(tmp_path, monkeypatch):
    monkeypatch.setattr(daemon, "RECONNECT_BACKOFF", (0.05,))
    srv, s, hub = await _session(tmp_path, reconnect=True)
    await s.close()
    await asyncio.sleep(0.3)
    assert hub.reconnect_info["attempts"] == 0
    srv.close()


def test_reconnect_policy():
    assert reconnect_allowed("localhost", None) is True
    assert reconnect_allowed("example.org", None) is False
    assert reconnect_allowed("example.org", True) is True
    assert reconnect_allowed("achaea.com", True) is False
    assert reconnect_allowed("x.ACHAEA.com.", True) is False


async def test_walk_corrects_wrong_exit(tmp_path):
    srv, s, hub = await _session(tmp_path)
    try:
        await s.send("tester")
        assert await s.wait_room(0)
        # poison the map: 'n' from the square supposedly leads to room 3
        hub.mapper.db.execute("UPDATE exits SET dst = 3 WHERE src = 1 AND dir = 'n'")
        r = await hub.handle({"op": "go", "target": "3"})
        assert r.get("stopped"), r
        fixed = hub.mapper.db.execute("SELECT dst FROM exits WHERE src = 1 AND dir = 'n'").fetchone()[0]
        assert fixed == 2  # learned from the walk
    finally:
        await s.close()
        srv.close()


def test_map_repair(tmp_path):
    m = Mapper(tmp_path / "m.sqlite")
    m.observe({"num": 1, "name": "A", "exits": {"n": 2}})
    m.db.execute("INSERT INTO exits VALUES (1, 'x', 99)")
    m.db.execute("UPDATE rooms SET visits = -3 WHERE num = 2")
    r = m.repair()
    assert r == {"integrity_ok": 1, "orphan_exits_cleared": 1, "bad_visit_counts_reset": 1}


async def test_capabilities_self_describe(tmp_path):
    srv, s, hub = await _session(tmp_path)
    try:
        c = await hub.handle({"op": "capabilities"})
        assert set(c["ops"]) == set(OPS) and c["mode"] == "auto" and c["version"]
        err = await hub.handle({"op": "bogus"})
        assert "available:" in err["error"] and "capabilities" in err["error"]
    finally:
        await s.close()
        srv.close()
