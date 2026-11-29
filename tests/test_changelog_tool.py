# SPDX-License-Identifier: EUPL-1.2
"""tools/changelog.py: the real fragments are well formed, and show/release work on a throwaway repository
(so the test does not depend on whether fragments are waiting right now)."""
import shutil
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "changelog.py"


def run(tool: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(tool), *args], capture_output=True, text=True, encoding="utf-8")


def test_fragments_are_well_formed() -> None:
    r = run(TOOL, "check")
    assert r.returncode == 0, r.stdout + r.stderr


def test_show_and_release_on_a_scratch_repo(tmp_path: Path) -> None:
    (tmp_path / "tools").mkdir()
    tool = tmp_path / "tools" / "changelog.py"
    shutil.copy(TOOL, tool)
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "changelog.d" / "1.added.md").write_text("- A new thing.\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n", encoding="utf-8")

    r = run(tool, "show")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "A new thing." in r.stdout

    r = run(tool, "release", "9.9.9", "--date", "2026-01-01")
    assert r.returncode == 0, r.stdout + r.stderr
    text = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [9.9.9] - 2026-01-01" in text and "A new thing." in text
    assert not (tmp_path / "changelog.d" / "1.added.md").exists()
    r = run(tool, "release", "9.9.9")
    assert r.returncode != 0  # release tags never move
