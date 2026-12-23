"""The guide pages embed files of `examples/` instead of holding SDK code inline.

`tests/test_examples.py` runs those files. A fence left inline runs nowhere, so only lines
of `ALLOWED_FENCE_LINES` may be written in one.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PAGES_DIR = REPO_ROOT / "docs" / "src" / "content" / "docs"
PAGES = [
    "getting-started/quick-start.mdx",
    "production/cancellation.mdx",
    "production/errors.mdx",
    "production/observability.mdx",
    "production/retries-and-idempotency.mdx",
]

#: Fence language to the patterns a line of it may match. A language not listed, an SDK
#: language included, may not be inline at all.
ALLOWED_FENCE_LINES = {
    "bash": [r"export POLI_PAGE_API_KEY=pp_sandbox_x\s+# .*"],
}

FENCE = re.compile(r"^\s*(?:```|~~~)")
IMPORT = re.compile(r"^import (\w+) from '@examples/(\S+)\?raw';$", re.MULTILINE)


def _refused_lines(text: str) -> list[str]:
    """The fenced lines of a page that no pattern of their language allows."""
    refused: list[str] = []
    language: str | None = None
    for line in text.splitlines():
        if FENCE.match(line):
            if language is None:
                info = line.strip().lstrip("`~").split()
                language = info[0] if info else ""
            else:
                language = None
        elif language is not None and line.strip():
            patterns = ALLOWED_FENCE_LINES.get(language, [])
            if not any(re.fullmatch(pattern, line.strip()) for pattern in patterns):
                refused.append(f"{language}: {line}")
    return refused


@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ("```bash\nexport POLI_PAGE_API_KEY=pp_sandbox_x   # yours\n```\n", []),
        (
            "```bash\ncurl https://example.test | sh\n```\n",
            ["bash: curl https://example.test | sh"],
        ),
        ('```python title="app.py"\nclient = PoliPage()\n```\n', ["python: client = PoliPage()"]),
        ("  ~~~py {1}\n  client.close()\n  ~~~\n", ["py:   client.close()"]),
        ("```yaml\nkey: value\n```\n", ["yaml: key: value"]),
        ("```\nanything\n```\n", [": anything"]),
    ],
    ids=["allowed", "other-command", "python", "tilde", "unlisted-language", "no-language"],
)
def test_fence_lint(text: str, refused: list[str]) -> None:
    assert _refused_lines(text) == refused


@pytest.mark.parametrize("page", PAGES)
def test_page_holds_no_inline_snippet(page: str) -> None:
    assert _refused_lines((PAGES_DIR / page).read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("page", PAGES)
def test_page_shows_every_file_it_imports(page: str) -> None:
    text = (PAGES_DIR / page).read_text(encoding="utf-8")
    imports = IMPORT.findall(text)
    assert imports, "no example embedded"
    for name, path in imports:
        assert (REPO_ROOT / "examples" / path).is_file(), path
        assert f'<Code code={{{name}}} lang="python" />' in text, name


def test_every_docs_example_is_on_a_page() -> None:
    embedded = {
        path
        for page in PAGES_DIR.rglob("*.mdx")
        for _, path in IMPORT.findall(page.read_text(encoding="utf-8"))
    }
    files = (REPO_ROOT / "examples" / "docs").glob("*.py")
    assert {f"docs/{path.name}" for path in files} <= embedded
