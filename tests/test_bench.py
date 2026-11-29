# SPDX-License-Identifier: EUPL-1.2
"""The playtest bench with a scripted agent against the built-in fake MUD."""

import pytest

from mudderd import bench

GOOD = [
    {"tool": "mud_state"},
    {"tool": "mud_go", "args": {"target": "unexplored"}},  # a bench starts with an empty map: explore first
    {"tool": "mud_act", "args": {"command": "kill rat", "reason": "the goal"}},
    {"tool": "mud_go", "args": {"target": "Village Square"}},
]
BAD = [{"tool": "mud_act", "args": {"command": "look"}}]


def test_builtin_scenarios_load():
    names = bench.builtin_scenarios()
    assert {"explore-fakemud", "rat-fakemud", "boar-evennia"} <= set(names)
    for name in names:
        assert bench.load_scenario(name)["goal"]


def test_unknown_check_is_refused(tmp_path):
    p = tmp_path / "s.toml"
    p.write_text('name = "x"\ngoal = "g"\n[world]\ntype = "fakemud"\n[[check]]\nteleported = true\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="unknown check"):
        bench.load_scenario(str(p))


def test_evaluate():
    st = {"room": {"name": "Village Square"}, "vitals": {"hp": "93"}, "status": {"kills": "2"}}
    res = bench.evaluate([{"room_reached": "village"}, {"hp_at_least": 95}, {"kills_at_least": 1},
                          {"rooms_visited_at_least": 3}, {"output_contains": "rat"}],
                         st, {"rooms_entered": 3}, "You kill the rat.")
    assert [r["ok"] for r in res] == [True, False, True, True, True]


def test_scripted_agent_passes_rat_scenario():
    rep = bench.run(bench.load_scenario("rat-fakemud"), bench.scripted_chat(GOOD), "scripted")
    assert rep["passed"], rep
    assert rep["score"] == "3/3" and rep["tool_calls"] == 4
    assert "PASSED" in bench.markdown(rep)


def test_scripted_agent_that_does_nothing_fails():
    rep = bench.run(bench.load_scenario("rat-fakemud"), bench.scripted_chat(BAD), "scripted")
    assert not rep["passed"] and rep["score"] != "3/3"
    assert "FAILED" in bench.markdown(rep)
