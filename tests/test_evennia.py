"""Integration test against the local Evennia target (servers/evennia). Skipped when it is not running."""

import os
import socket
from pathlib import Path

import pytest

from mudderd.session import MudSession

LOGIN = Path(os.environ.get("EVENNIA_CREDS_DIR", Path(__file__).resolve().parent.parent / "servers" / "evennia")) / ".login"


def _up() -> bool:
    try:
        socket.create_connection(("127.0.0.1", 4100), timeout=0.5).close()
        return LOGIN.exists()
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not _up(), reason="Evennia test target not running (servers/evennia/up.py)")


async def test_evennia_gmcp_roundtrip():
    s = MudSession("127.0.0.1", 4100)
    await s.connect()
    try:
        assert await s.wait_for(r"connect <username> <password>", timeout=10)
        seq = await s.send(LOGIN.read_text(encoding="utf-8").strip(), secret=True)
        assert await s.wait_for(r"^Exits:", since=seq, timeout=10)
        await s.read(s.seq, wait=0.5)
        st = s.summary()
        assert st["room"]["name"]
        assert "exits" in st["room"]
        assert st["vitals"]["maxhp"] == "100"
        before = st["room"]["num"]
        exit_name = next(iter(st["room"]["exits"]))
        seq = await s.send(exit_name)
        await s.read(seq, wait=5)
        assert s.summary()["room"]["num"] != before  # Room.Info pushed on move
    finally:
        await s.close()
