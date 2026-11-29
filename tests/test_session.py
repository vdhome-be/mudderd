import asyncio

import pytest

from mudderd.daemon import Hub
from mudderd.policy import PolicyError, resolve_mode
from mudderd.session import MudSession

import fakemud


@pytest.fixture
async def mud():
    log: list[str] = []
    srv = await fakemud.start(0, log)
    port = srv.sockets[0].getsockname()[1]
    s = MudSession("127.0.0.1", port, prompt_idle=0.15)
    await s.connect()
    yield s, log
    await s.close()
    srv.close()


async def test_prompt_and_login(mud):
    s, _ = mud
    r = await s.read(0, wait=3)
    texts = [ln["text"] for ln in r["lines"]]
    assert "FakeMUD" in texts
    assert any(t.startswith("What is your name?") for t in texts), texts


async def test_gmcp_state_and_move(mud):
    s, log = mud
    await s.read(0, wait=3)
    seq = await s.send("tester")
    await s.read(seq, wait=3)
    assert any(line.startswith("GMCP Core.Supports.Set") for line in log), log
    assert s.summary()["room"]["name"] == "Village Square"
    seq = await s.send("north")
    r = await s.read(seq, wait=3)
    assert any("Forest Edge" in ln["text"] for ln in r["lines"])
    assert s.summary()["room"]["exits"] == {"s": 1, "e": 3}
    seq = await s.send("kill rat")
    await s.read(seq, wait=3)
    assert s.summary()["vitals"] == {"hp": "93", "maxhp": "100"}  # dict updates merge


async def test_secret_masked(mud):
    s, log = mud
    await s.read(0, wait=3)
    await s.send("hunter2", secret=True)
    assert s.lines[-1].text == "***"
    await asyncio.sleep(0.3)
    assert "hunter2" in log  # still reached the server


async def test_advise_mode_queues_until_approved(mud):
    s, log = mud
    await s.read(0, wait=3)
    hub = Hub(s, "advise", "t")
    r = await hub.handle({"op": "act", "cmd": "look", "reason": "orient"})
    assert r["proposed"] and "look" not in log
    r = await hub.handle({"op": "approve"})
    assert r["sent"]
    await asyncio.sleep(0.3)
    assert "look" in log
    assert (await hub.handle({"op": "act", "cmd": "a\nb"}))["error"]


def test_policy():
    assert resolve_mode("achaea.com", None) == "advise"
    assert resolve_mode("play.achaea.com", "advise") == "advise"
    with pytest.raises(PolicyError):
        resolve_mode("achaea.com", "auto")
    assert resolve_mode("localhost", None) == "auto"
    assert resolve_mode("example.org", None) == "advise"
    assert resolve_mode("example.org", "auto") == "auto"


async def test_short_secret_is_refused_and_not_sent(mud):
    s, log = mud
    await s.read(0, wait=3)
    with pytest.raises(ValueError, match="at least 6"):
        await s.send("abc", secret=True)
    assert "abc" not in log
