# SPDX-License-Identifier: EUPL-1.2
"""__version__ must match pyproject.toml, so `mud version` never reports a stale release."""

import tomllib
from pathlib import Path

import mudderd


def test_version_matches_pyproject():
    py = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert mudderd.__version__ == py["project"]["version"]
