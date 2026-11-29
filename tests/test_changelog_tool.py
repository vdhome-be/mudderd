# SPDX-License-Identifier: EUPL-1.2
"""tools/changelog.py works on the real repository: the fragments are well formed and `show` can fold them."""
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "changelog.py"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, encoding="utf-8")


def test_fragments_are_well_formed() -> None:
    r = run("check")
    assert r.returncode == 0, r.stdout + r.stderr


def test_show_prints_the_coming_release_notes() -> None:
    r = run("show")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip()
