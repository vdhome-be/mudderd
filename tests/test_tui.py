# SPDX-License-Identifier: EUPL-1.2
"""mud tui against a real daemon (advise mode) and the fake MUD, driven by Textual's pilot."""

from __future__ import annotations

import socket
import subprocess
import sys
import time

import pytest

pytest.importorskip("textual")

from mudderd.control import call  # noqa: E402
from mudderd.tui import MudderTUI, PROMPT_RE, fold_prompt, idle_text  # noqa: E402


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("MUDDER_HOME", str(tmp_path))
    monkeypatch.setenv("MUDDER_ASSUME_HUMAN", "1")
    port = free_port()
    mud = subprocess.Popen([sys.executable, "-m", "mudderd.fakemud", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    from mudderd.cli import main

    main(["start", "127.0.0.1", str(port), "--mode", "advise"])
    call("default", "wait", pattern="name", timeout=5, prefer_human=True, wait_s=5)
    call("default", "send", cmd="tester")
    call("default", "wait", pattern="^Exits", timeout=5, prefer_human=True, wait_s=5)
    yield "default"
    try:
        call("default", "stop")
    finally:
        mud.terminate()


def test_prompt_folding_pattern():
    assert PROMPT_RE.match("353h, 381m, 615e, 585w ex-")
    assert PROMPT_RE.match("100h> ")
    assert not PROMPT_RE.match("Village Square")
    assert fold_prompt("353h, 381m, 615e, 585w ex-") is None
    assert fold_prompt("100h> ") is None
    assert fold_prompt("100h> Forest Edge") == "Forest Edge"  # message on the prompt line is kept
    assert fold_prompt("Village Square") == "Village Square"


def test_idle_text():
    assert str(idle_text(30)) == ""
    assert "idle 2m" in str(idle_text(130)) and "log you out" not in str(idle_text(130))
    assert "log you out" in str(idle_text(16 * 60))


async def test_tui_status_proposals_and_approve(session):
    app = MudderTUI(session)
    async with app.run_test(size=(140, 40)) as pilot:
        for _ in range(20):
            await pilot.pause(0.25)
            if "Village Square" in str(app.query_one("#status").render()):
                break
        assert "Village Square" in str(app.query_one("#status").render())
        game_text = "\n".join(str(line.text) for line in app.query_one("#game").lines)
        assert "Village Square" in game_text and "100h>" not in game_text  # prompt folded away

        r = call(session, "act", agent_only=True, cmd="look", reason="orient")
        assert r.get("proposed")
        for _ in range(20):
            await pilot.pause(0.25)
            if app.shown:
                break
        assert app.shown == [r["id"]]
        await pilot.press("ctrl+y")
        for _ in range(20):
            await pilot.pause(0.25)
            if not call(session, "pending")["pending"]:
                break
        assert not call(session, "pending")["pending"]
        lines = call(session, "read", since=0, limit=200)["lines"]
        assert any(ln["kind"] == "in" and ln["text"] == "look" for ln in lines)

        await pilot.click("#cmd")
        await pilot.press(*"north", "enter")
        for _ in range(20):
            await pilot.pause(0.25)
            # One poll reads the game lines before the state, so the status bar can be one poll ahead: wait for both.
            game_text = "\n".join(str(line.text) for line in app.query_one("#game").lines)
            if "Forest Edge" in str(app.query_one("#status").render()) and "Forest Edge" in game_text:
                break
        assert "Forest Edge" in str(app.query_one("#status").render())
        assert "Forest Edge" in game_text  # the room line after a newline-less prompt survives folding
