"""The snippets of the README and the docs pages are the files under `examples/`.

A docs page imports its file (`?raw`) and shows it; the README, which GitHub and PyPI render
as is, holds a copy under an `<!-- example: <file> -->` marker. Every file under `examples/`
is type-checked, so a renamed method or input key fails, and runs against a local server that
answers with the contract's `<method>.ok` cases (`POLI_CONTRACT`, as in `test_contract.py`).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest
from mypy import api as mypy_api
from test_contract import TEST_API_KEY, MockServer, RecordedRequest, _load_contract

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/src/content/docs"
PAGES = (
    "README.md",
    f"{DOCS}/concepts/authentication.mdx",
    f"{DOCS}/concepts/configuration.mdx",
    f"{DOCS}/concepts/output-handling.mdx",
    f"{DOCS}/concepts/render-modes.mdx",
    f"{DOCS}/getting-started/install.mdx",
    f"{DOCS}/getting-started/quick-start.mdx",
    f"{DOCS}/production/cancellation.mdx",
    f"{DOCS}/production/errors.mdx",
    f"{DOCS}/production/observability.mdx",
    f"{DOCS}/production/retries-and-idempotency.mdx",
)
EXAMPLES = sorted(
    path.relative_to(REPO_ROOT).as_posix() for path in REPO_ROOT.glob("examples/**/*.py")
)

#: The lines a fence that is not an example may hold, by language; `text` is free.
ALLOWED_LINES: dict[str, tuple[str, ...]] = {
    "bash": (
        r"(pip install|uv add|poetry add) poli-page",
        r'pip install "poli-page @ git\+https://github\.com/poli-page/sdk-python@<commit>"',
        r"uv add git\+https://github\.com/poli-page/sdk-python --rev <commit>",
        r"python demo/(sync|async)_demo\.py",
        r"export POLI_PAGE_API_KEY=pp_sandbox_x",
    ),
    "json": (),
    "yaml": (),
}

_FENCE = re.compile(
    r"^(?:<!-- example: (?P<marker>\S+) -->\n)?```(?P<lang>\S*)\n(?P<body>.*?)^```$",
    re.MULTILINE | re.DOTALL,
)
_RAW_IMPORT = re.compile(r"^import (\w+) from '@examples/(\S+)\?raw';$", re.MULTILINE)
_CODE_TAG = re.compile(r"<Code\b[^>]*>")
_EMBED = re.compile(r'<Code code=\{(\w+)\} lang="python" />')


def _read(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def _embedded(page: str) -> list[str]:
    """The example files `page` shows, in order."""
    text = _read(page)
    if page == "README.md":
        return [m["marker"] for m in _FENCE.finditer(text) if m["marker"]]
    imports = {name: f"examples/{path}" for name, path in _RAW_IMPORT.findall(text)}
    return [imports[name] for name in _EMBED.findall(text)]


@pytest.mark.parametrize("page", PAGES)
def test_page_holds_no_inline_snippet(page: str) -> None:
    text = _read(page)
    fences = list(_FENCE.finditer(text))
    delimiters = re.findall(r"^\s*(?:```|~~~)", text, re.MULTILINE)
    assert len(fences) * 2 == len(delimiters), "unread fence"
    for fence in fences:
        lang, body, marker = fence["lang"], fence["body"], fence["marker"]
        if marker:
            assert page == "README.md", f"{marker}: a docs page imports the file"
            assert (lang, body) == ("python", _read(marker)), f"copy differs from {marker}"
        elif lang != "text":
            assert lang in ALLOWED_LINES, f"inline `{lang}` fence:\n{body}"
            for line in body.splitlines():
                command = line.split("#")[0].strip()
                assert not command or any(
                    re.fullmatch(allowed, command) for allowed in ALLOWED_LINES[lang]
                ), f"`{lang}` line not on the allow-list: {line}"
    if page != "README.md":
        assert _CODE_TAG.findall(text) == [m[0] for m in _EMBED.finditer(text)], "inline <Code>"
    assert _embedded(page), "the page shows no example"
    assert [path for path in _embedded(page) if path not in EXAMPLES] == []


def test_every_docs_example_is_shown() -> None:
    shown = {path for page in PAGES for path in _embedded(page)}
    assert [p for p in EXAMPLES if p.startswith("examples/docs/") and p not in shown] == []


def test_examples_type_check(tmp_path: Path) -> None:
    out, err, status = mypy_api.run(
        [
            "--check-untyped-defs",
            f"--cache-dir={tmp_path}",
            *(str(REPO_ROOT / path) for path in EXAMPLES),
        ]
    )
    assert status == 0, out + err


class ContractServer(MockServer):
    """Answers each route of the contract's `<method>.ok` cases, for any document id."""

    def __init__(self, contract: Mapping[str, Any]) -> None:
        super().__init__([])
        self.routes: list[tuple[str, re.Pattern[str], Mapping[str, Any]]] = []
        self.unmatched: list[str] = []
        for case in cast(list[dict[str, Any]], contract["cases"]):
            if not case["id"].endswith(".ok"):
                continue
            for request, response in zip(
                case["expect"]["requests"], case["responses"], strict=True
            ):
                path = re.escape(request["path"].partition("?")[0])
                any_id = re.sub(r"[0-9a-f]{8}(?:\\-[0-9a-f]+){4}", "[^/]+", path)
                self.routes.append((request["method"], re.compile(any_id), response))

    def _record(self, request: RecordedRequest) -> Mapping[str, Any] | None:
        for method, path, response in self.routes:
            if method == request.method and path.fullmatch(request.path.partition("?")[0]):
                return response
        self.unmatched.append(f"{request.method} {request.path}")
        return None


@pytest.mark.parametrize("example", EXAMPLES)
def test_example_runs(example: str, tmp_path: Path) -> None:
    contract_path = os.environ.get("POLI_CONTRACT")
    if not contract_path:
        pytest.fail("POLI_CONTRACT is not set (see test_contract.py)")
    # The file the verification examples read.
    (tmp_path / "invoice.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    server = ContractServer(_load_contract(contract_path))
    try:
        run = subprocess.run(
            [sys.executable, str(REPO_ROOT / example)],
            cwd=tmp_path,
            env={
                **os.environ,
                "POLI_PAGE_API_KEY": TEST_API_KEY,
                "POLI_PAGE_BASE_URL": server.origin,
                # Redirected output on Windows: an example must print what cp1252 can encode.
                "PYTHONIOENCODING": "cp1252",
            },
            capture_output=True,
            encoding="cp1252",
            timeout=60,
        )
    finally:
        server.close()
    assert run.returncode == 0, run.stderr
    assert (server.unmatched, server.errors) == ([], [])
