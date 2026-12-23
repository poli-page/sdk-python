"""What the source distribution ships."""

from __future__ import annotations

import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_sdist_ships_the_contract_pin() -> None:
    # tests/test_contract.py and the release scripts, all shipped, send the reader to this file.
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    include = pyproject["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    assert "/api-contract.pin" in include
