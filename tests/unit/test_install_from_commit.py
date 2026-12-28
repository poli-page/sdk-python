"""`main` carries the next real version, so an install from one of its commits reports it."""

from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from packaging.version import Version

from poli_page import __version__

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run(*command: str) -> None:
    done = subprocess.run(command, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.skipif(not (REPO_ROOT / ".git").exists(), reason="needs a git checkout")
def test_a_commit_installs_with_the_version_of_version_py(tmp_path: Path) -> None:
    # What `pip install git+…@<commit>` does: clone the commit, build its wheel.
    clone, dist = tmp_path / "clone", tmp_path / "dist"
    _run("git", "clone", "-q", str(REPO_ROOT), str(clone))
    # The clone's, not the imported one: a bump not committed yet is not in the wheel.
    source = (clone / "src" / "poli_page" / "_version.py").read_text(encoding="utf-8")
    version = re.findall(r'^__version__ = "([^"]+)"', source, flags=re.MULTILINE)[0]
    # The build's isolated environment downloads hatchling: this test needs the network.
    _run(sys.executable, "-m", "build", "--wheel", "--outdir", str(dist), str(clone))
    (wheel,) = dist.glob("*.whl")
    with zipfile.ZipFile(wheel) as archive:
        metadata = archive.read(f"poli_page-{version}.dist-info/METADATA").decode()
    assert f"Version: {version}" in metadata.splitlines()


def test_the_version_is_ahead_of_the_last_release_while_changes_are_unreleased() -> None:
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased, last = re.split(r"^## \[", changelog, flags=re.MULTILINE)[1:3]
    released = Version(last.split("]")[0])
    if "\n- " in unreleased:
        assert Version(__version__) > released
    else:
        assert Version(__version__) == released


def test_the_version_is_not_behind_the_pinned_contract() -> None:
    # The release check refuses a version whose major.minor differs from the pinned contract's.
    # It asks the contract repository for the tag; the pin's label is enough offline.
    label = (REPO_ROOT / "api-contract.pin").read_text(encoding="utf-8").split()[1]
    assert Version(__version__).release[:2] >= Version(label).release[:2]
