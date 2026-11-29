"""The help gate: help, examples and adapters must match the code. Also proves the gate catches drift."""

from mudderd import guide
from mudderd.cli import build_parser


def test_help_estate_is_true():
    problems = guide.audit(build_parser())
    assert not problems, "\n".join(problems)


def test_gate_catches_drift(monkeypatch):
    ex = dict(guide.EXAMPLES)
    ex["teleport"] = ["uv run mud teleport home"]             # example for a command that does not exist
    ex["go"] = ["uv run mud go --fast unexplored"]            # example with an option that does not exist
    ex.pop("stats")                                          # a real command without examples
    monkeypatch.setattr(guide, "EXAMPLES", ex)
    topics = dict(guide.TOPICS)
    topics["files"] = ("x", "see harness/adapters/nonexistent/README.md")  # dead path
    monkeypatch.setattr(guide, "TOPICS", topics)
    tools = dict(guide.AGENT_TOOLS)
    tools["mud_fly"] = ("act", "new tool nobody exposed", {}, [])
    monkeypatch.setattr(guide, "AGENT_TOOLS", tools)

    problems = "\n".join(guide.audit(build_parser()))
    assert "'teleport'" in problems
    assert "go --fast unexplored" in problems
    assert "command 'stats' has no examples" in problems
    assert "nonexistent/README.md" in problems
    assert "mud_fly" in problems


def test_every_topic_renders_and_next_works():
    for t in list(guide.TOPICS) + ["tools", "ops", "commands", None]:
        assert guide.render(t).strip()
    assert "Next" in guide.next_steps("no_such_session") or "session" in guide.next_steps("no_such_session")
