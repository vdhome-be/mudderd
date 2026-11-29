"""The generic OpenAI-compatible loop, driven by a scripted fake model (no network, no real LLM)."""

import json

from mudderd import brain
from mudderd.protocol import AGENT_TOOLS


def test_tool_schemas_cover_all_tools():
    names = {t["function"]["name"] for t in brain.tool_schemas()}
    assert names == set(AGENT_TOOLS)


def test_loop_runs_tools_and_finishes(monkeypatch):
    seen = []

    def fake_call(session, op, agent_only=False, **req):
        assert agent_only, "adapters must only ever use the agent token"
        seen.append((op, req))
        return {"ok": True, "op": op, "last_seq": 5}

    monkeypatch.setattr(brain, "call", fake_call)
    script = [
        {"tool_calls": [{"id": "1", "function": {"name": "mud_state", "arguments": "{}"}}]},
        {"tool_calls": [{"id": "2", "function": {"name": "mud_go", "arguments": json.dumps({"target": "unexplored"})}},
                        {"id": "3", "function": {"name": "mud_act", "arguments": json.dumps({"command": "look"})}}]},
        {"tool_calls": [{"id": "4", "function": {"name": "send", "arguments": "{}"}}]},  # not a tool: refused
        {"content": "done: explored"},
    ]
    bodies = []

    def chat(body):
        bodies.append(json.loads(json.dumps(body)))  # snapshot: the loop keeps mutating its message list
        return {"choices": [{"message": {"role": "assistant", **script[len(bodies) - 1]}}]}

    out = brain.loop("explore", "fake", chat, log=lambda s: None)
    assert out == {"result": "done: explored", "steps": 4, "tool_calls": 4}
    assert [op for op, _ in seen] == ["state", "go", "act"]
    assert seen[2][1] == {"cmd": "look", "reason": ""}
    refused = json.loads(bodies[3]["messages"][-1]["content"])
    assert "unknown tool" in refused["error"]
