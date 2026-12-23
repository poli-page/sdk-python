"""What the source distribution ships."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "path",
    [
        # tests/test_contract.py and the release scripts, all shipped, send the reader to it.
        "/api-contract.pin",
        # tests/test_examples.py runs these.
        "/examples",
        # tests/unit/test_docs_snippets.py reads these.
        "/docs/src/content/docs",
    ],
)
def test_sdist_ships_what_the_shipped_tests_need(path: str) -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    include = pyproject["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    assert path in include
