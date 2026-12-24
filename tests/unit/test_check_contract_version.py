"""`scripts/check-contract-version.sh`: a release's major.minor must be the pinned contract's,
and a release that removes a public symbol of the last one must be a breaking bump.

Each test copies the scripts into an SDK checkout whose `origin` is itself, next to an
`api-contract.pin` that pins a commit of a local contract repository, tagged as the test needs,
and points `API_CONTRACT_REMOTE` at it. Bash and git run the script as the release does; on
Windows the test is skipped (a `bash` on the PATH may be WSL's, which cannot read the Windows
paths).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
SCRIPT = SCRIPTS / "check-contract-version.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None or shutil.which("git") is None,
    reason="needs bash and git on a POSIX system",
)

_GIT = [
    "git",
    "-c",
    "user.name=Test",
    "-c",
    "user.email=test@example.com",
    "-c",
    "commit.gpgsign=false",
    "-c",
    "tag.gpgsign=false",
    "-c",
    "init.defaultBranch=main",
]


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        [*_GIT, *args], cwd=cwd, check=True, capture_output=True, text=True, timeout=60
    )
    return done.stdout.strip()


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True)
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


class Contract:
    """A local contract repository and a checkout of the SDK layout that pins one commit."""

    def __init__(self, tmp_path: Path) -> None:
        self.remote = tmp_path / "api-contract"
        self.remote.mkdir()
        _git(self.remote, "init", "-q")
        self.sdk = tmp_path / "sdk"
        (self.sdk / "scripts").mkdir(parents=True)
        for script in (SCRIPT, SCRIPTS / "public_symbols.py"):
            shutil.copy(script, self.sdk / "scripts" / script.name)
        _git(self.sdk, "init", "-q")
        _git(self.sdk, "remote", "add", "origin", str(self.sdk))

    def commit(self) -> str:
        _git(self.remote, "commit", "-q", "--allow-empty", "-m", "contract")
        return _git(self.remote, "rev-parse", "HEAD")

    def tag(self, name: str, *, annotated: bool = True) -> None:
        if annotated:
            _git(self.remote, "tag", "-a", name, "-m", name)
        else:
            _git(self.remote, "tag", name)

    def pin(self, sha: str, label: str = "v9.9.9") -> None:
        (self.sdk / "api-contract.pin").write_text(f"{sha} {label}\n", encoding="utf-8")

    def pin_released(self, version: str) -> None:
        """Pins a contract commit tagged with `version`'s major.minor."""
        sha = self.commit()
        self.tag(f"v{version.rsplit('.', 1)[0]}.0")
        self.pin(sha)

    def write(self, sources: dict[str, str]) -> None:
        """Replaces the package's sources."""
        package = self.sdk / "src" / "poli_page"
        shutil.rmtree(package, ignore_errors=True)
        package.mkdir(parents=True)
        for name, source in sources.items():
            (package / name).write_text(source, encoding="utf-8")

    def release(self, version: str, sources: dict[str, str]) -> None:
        self.write(sources)
        _git(self.sdk, "add", "-A")
        _git(self.sdk, "commit", "-q", "--allow-empty", "-m", version)
        _git(self.sdk, "tag", "-a", f"v{version}", "-m", version)

    def check(self, *version: str, sdk: Path | None = None) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "API_CONTRACT_REMOTE": str(self.remote)}
        return subprocess.run(
            ["bash", str((sdk or self.sdk) / "scripts" / SCRIPT.name), *version],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )


@pytest.fixture
def contract(tmp_path: Path) -> Contract:
    return Contract(tmp_path)


@pytest.mark.parametrize("version", ["0.13.0", "v0.13.0", "0.13.4", "0.13.0rc1"])
def test_passes_for_the_pinned_major_minor(contract: Contract, version: str) -> None:
    sha = contract.commit()
    contract.tag("v0.13.0-dev.1")
    contract.tag("v0.13.0")
    contract.pin(sha)  # the label says v9.9.9: only the tag on the commit counts
    result = contract.check(version)
    assert result.returncode == 0, result.stderr
    assert "API contract v0.13.0" in result.stdout


def test_reads_a_lightweight_tag(contract: Contract) -> None:
    sha = contract.commit()
    contract.tag("v0.13.0", annotated=False)
    contract.pin(sha)
    assert contract.check("0.13.0").returncode == 0


def test_fails_for_another_major_minor_and_names_both(contract: Contract) -> None:
    old = contract.commit()
    contract.tag("v0.12.0")
    contract.commit()
    contract.tag("v0.13.0")
    contract.pin(old, "v0.13.0")  # a label that lies
    result = contract.check("0.13.0")
    assert result.returncode == 1
    assert "release v0.13.0 and the pinned API contract v0.12.0" in result.stderr
    assert "pin the contract v0.13.x, or release v0.12.x" in result.stderr


def test_fails_when_the_pinned_commit_has_only_a_prerelease_tag(contract: Contract) -> None:
    sha = contract.commit()
    contract.tag("v0.13.0-dev.1")
    contract.pin(sha)
    result = contract.check("0.13.0")
    assert result.returncode == 1
    assert "has no stable vX.Y.Z tag" in result.stderr


def test_fails_without_a_pin(contract: Contract) -> None:
    contract.commit()
    result = contract.check("0.13.0")
    assert result.returncode == 1
    assert "api-contract.pin: the first line must be" in result.stderr


@pytest.mark.parametrize(
    "line", ["", "abc123 v0.13.0", "{sha}", "{sha} 0.13.0", "{sha} v0.13.0 extra"]
)
def test_fails_for_a_malformed_pin(contract: Contract, line: str) -> None:
    sha = contract.commit()
    contract.tag("v0.13.0")
    (contract.sdk / "api-contract.pin").write_text(line.format(sha=sha) + "\n", encoding="utf-8")
    result = contract.check("0.13.0")
    assert result.returncode == 1
    assert "api-contract.pin: the first line must be" in result.stderr


@pytest.mark.parametrize("version", ["0.13", "latest", ""])
def test_fails_for_a_version_that_is_not_x_y_z(contract: Contract, version: str) -> None:
    sha = contract.commit()
    contract.tag("v0.13.0")
    contract.pin(sha)
    result = contract.check(version)
    assert result.returncode == 1
    assert "is not X.Y.Z" in result.stderr


#: A package with one public symbol of each kind, and private ones beside them.
RELEASED = {
    "__init__.py": (
        "from poli_page._client import PoliPage\n"
        '__all__ = ["PoliPage", "error_codes", "render_to_file"]\n'
    ),
    "_client.py": (
        "class _Base:\n"
        "    request_id: str\n"
        "class PoliPage(_Base):\n"
        "    def __init__(self, *, api_key=None, timeout=1):\n"
        "        self.timeout: float = timeout\n"
        "        self._api_key = api_key\n"
        "    def close(self): ...\n"
        "    def __enter__(self): ...\n"
        "    def __exit__(self, exc_type, exc, tb): ...\n"
        "    async def __aenter__(self): ...\n"
        "    async def __aexit__(self, exc_type, exc, tb): ...\n"
        "    def render(self, input, *, retries=0): ...\n"
        "    def _request(self, path): ...\n"
        "def _helper(): ...\n"
    ),
    "error_codes.py": 'ABORTED = "aborted"\nTIMEOUT = "timeout"\n',
    "fs.py": "def render_to_file(path, options=None): ...\n",
}


@pytest.mark.parametrize(
    ("file", "old", "new", "removed"),
    [
        ("error_codes.py", 'ABORTED = "aborted"\n', "", "poli_page.error_codes.ABORTED"),
        ("__init__.py", ' "render_to_file"', "", "poli_page.render_to_file"),
        ("fs.py", "render_to_file", "write_file", "poli_page.fs.render_to_file"),
        ("fs.py", ", options=None", "", "poli_page.fs.render_to_file(options)"),
        ("_client.py", "    def close(self): ...\n", "", "PoliPage.close"),
        ("_client.py", ", *, retries=0", "", "PoliPage.render(retries)"),
        ("_client.py", "api_key=None, ", "", "PoliPage(api_key)"),
        ("_client.py", "self.timeout: float", "self._timeout: float", "PoliPage.timeout"),
        ("_client.py", "    request_id: str\n", "    pass\n", "PoliPage.request_id"),
        ("_client.py", "    def __enter__(self): ...\n", "", "PoliPage.__enter__"),
        ("_client.py", "    def __exit__(self, exc_type, exc, tb): ...\n", "", "PoliPage.__exit__"),
        ("_client.py", "    async def __aenter__(self): ...\n", "", "PoliPage.__aenter__"),
        (
            "_client.py",
            "    async def __aexit__(self, exc_type, exc, tb): ...\n",
            "",
            "PoliPage.__aexit__",
        ),
    ],
)
def test_fails_for_a_removed_public_symbol_without_a_breaking_bump(
    contract: Contract, file: str, old: str, new: str, removed: str
) -> None:
    assert old in RELEASED[file]
    contract.release("0.29.0", RELEASED)
    contract.write({**RELEASED, file: RELEASED[file].replace(old, new)})
    contract.pin_released("0.29.1")
    result = contract.check("0.29.1")
    assert result.returncode == 1, result.stdout
    assert "release v0.29.1 removes public symbols of v0.29.0" in result.stderr
    assert removed in result.stderr.splitlines()


@pytest.mark.parametrize(
    ("last", "version", "status"),
    [
        ("0.29.0", "0.29.1", 1),
        ("0.29.0", "0.29.1rc1", 1),
        ("0.29.0", "0.30.0", 0),
        ("0.29.0", "1.0.0", 0),
        ("1.2.0", "1.3.0", 1),
        ("1.2.0", "2.0.0", 0),
    ],
)
def test_a_removal_needs_a_new_major_or_a_new_minor_on_0x(
    contract: Contract, last: str, version: str, status: int
) -> None:
    contract.release(last, RELEASED)
    contract.write({**RELEASED, "error_codes.py": ""})
    contract.pin_released(version.removesuffix("rc1"))
    result = contract.check(version)
    assert result.returncode == status, result.stderr


def test_passes_when_every_public_symbol_is_still_there(contract: Contract) -> None:
    contract.release("0.29.0", RELEASED)
    client = (
        RELEASED["_client.py"]
        .replace("    def close(self): ...\n", "")
        .replace("    request_id: str\n", "    request_id: str\n    def close(self): ...\n")
        .replace("    def _request(self, path): ...\n", "    def added(self): ...\n")
        .replace("def _helper(): ...\n", "")
    )
    sources = {name: source for name, source in RELEASED.items() if name != "_client.py"}
    contract.write({**sources, "_moved.py": client})
    contract.pin_released("0.29.1")
    result = contract.check("0.29.1")
    assert result.returncode == 0, result.stderr
    assert "every public symbol of v0.29.0 is still there" in result.stdout


def test_compares_with_the_newest_release_below_this_one(contract: Contract) -> None:
    contract.release("0.29.9", RELEASED)
    contract.release("0.29.10", {**RELEASED, "error_codes.py": 'TIMEOUT = "timeout"\n'})
    # The Publish workflow runs on the release's own tag, and a newer line may exist.
    contract.release("0.29.11", {**RELEASED, "error_codes.py": ""})
    contract.release("0.30.0", RELEASED)
    contract.write({**RELEASED, "error_codes.py": ""})
    contract.pin_released("0.29.11")
    result = contract.check("0.29.11")
    assert result.returncode == 1
    assert "of v0.29.10" in result.stderr
    assert "poli_page.error_codes.TIMEOUT" in result.stderr
    assert "ABORTED" not in result.stderr


def test_fails_while_the_last_release_has_a_tag_that_origin_lacks(
    contract: Contract, tmp_path: Path
) -> None:
    contract.release("0.19.0", RELEASED)
    origin = tmp_path / "origin"
    _git(tmp_path, "clone", "-q", str(contract.sdk), str(origin))
    _git(contract.sdk, "remote", "set-url", "origin", str(origin))
    # scripts/release.sh tags locally; pushing the tag is a separate step.
    contract.release("0.29.0", RELEASED)
    contract.pin_released("0.29.1")
    result = contract.check("0.29.1")
    assert result.returncode == 1, result.stdout
    assert "push v0.29.0 first" in result.stderr


def test_lists_the_symbols_with_the_python_of_the_venv(
    contract: Contract, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    contract.release("0.29.0", RELEASED)
    contract.pin_released("0.29.1")
    # A python3 too old for the script, as macOS's own is; release.sh uses .venv's.
    _executable(tmp_path / "bin" / "python3", "exit 1")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    _executable(contract.sdk / ".venv" / "bin" / "python", f'exec "{sys.executable}" "$@"')
    result = contract.check("0.29.1")
    assert result.returncode == 0, result.stderr


def test_fetches_the_last_release_into_a_shallow_checkout(
    contract: Contract, tmp_path: Path
) -> None:
    contract.release("0.29.0", RELEASED)
    contract.write({**RELEASED, "error_codes.py": ""})
    contract.pin_released("0.29.1")
    _git(contract.sdk, "add", "-A")
    _git(contract.sdk, "commit", "-q", "-m", "next")
    # What actions/checkout leaves the Publish workflow: one commit and no tag.
    clone = tmp_path / "checkout"
    url = contract.sdk.as_uri()
    _git(tmp_path, "clone", "-q", "--depth", "1", "--no-tags", url, str(clone))
    result = contract.check("0.29.1", sdk=clone)
    assert result.returncode == 1
    assert "poli_page.error_codes.ABORTED" in result.stderr


def test_checks_the_version_of_version_py_by_default(contract: Contract) -> None:
    contract.write({"_version.py": '__version__ = "0.29.0"\n'})
    contract.pin_released("0.29.0")
    result = contract.check()
    assert result.returncode == 0, result.stderr
    assert "matches release v0.29.0" in result.stdout
