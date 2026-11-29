import json

from mudderd import canary, doctor
from mudderd.mapper import Mapper


async def test_canary_all_green():
    rep = await canary.run()
    assert rep["ok"], canary.render(rep)
    assert rep["total"] >= 9


def test_doctor_detects_and_fixes(tmp_path, monkeypatch):
    monkeypatch.setenv("MUDDER_HOME", str(tmp_path))
    # stale session file pointing at a dead port, a crash report, a damaged map
    (tmp_path / "ghost.json").write_text(json.dumps({"port": 1, "token": "x", "host": "h", "mud_port": 1, "mode": "auto"}))
    (tmp_path / "ghost.err").write_text("OSError: boom")
    (tmp_path / "maps").mkdir()
    m = Mapper(tmp_path / "maps" / "h_1.sqlite")
    m.observe({"num": 1, "exits": {"n": 2}})
    m.db.execute("INSERT INTO exits VALUES (1, 'x', 99)")
    m.db.commit()
    m.close()

    res = {r["check"]: r for r in doctor.run(fix=False)}
    assert res["session ghost"]["status"] == "fail" and "next" in res["session ghost"]
    assert res["crash report ghost"]["status"] == "warn"
    assert res["map h_1"]["status"] == "warn"

    fixed = {r["check"]: r for r in doctor.run(fix=True)}
    assert fixed["session ghost"]["status"] == "ok" and not (tmp_path / "ghost.json").exists()
    assert not (tmp_path / "ghost.err").exists()
    assert "orphan_exits_cleared': 1" in fixed["map h_1"]["detail"]
    again = {r["check"]: r for r in doctor.run(fix=False)}
    assert again["map h_1"]["status"] == "ok" and again["sessions"]["status"] == "ok"
