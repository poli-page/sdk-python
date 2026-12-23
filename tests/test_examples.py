"""Every file of `examples/`, which the docs site embeds, runs against the contract's answers.

The answers come from the cases of `contract.json`, so this file needs `POLI_CONTRACT` like
`tests/test_contract.py`. Each run checks the requests sent: the SDK drops an input key it
does not know, so a renamed key shows only there.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import runpy
from collections.abc import Awaitable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from test_contract import _answer_parts, _load_contract

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"
BASE_URL = "http://poli.test"
DOCUMENT_ID = "doc_abc123"

#: An attempt that times out, as no answer of the contract can without waiting.
TIMEOUT: dict[str, Any] = {"fault": "timeout"}
#: An attempt that never answers, for the deadline of the caller to cut (async clients only).
HANG: dict[str, Any] = {"fault": "hang"}
#: The PDF the presigned URL of a descriptor answers.
PDF = ("render.pdf.ok", 1)

#: A case id (all its responses), one response of a case, or a step of its own.
Answer = str | tuple[str, int] | dict[str, Any]
#: (method, path, JSON body)
Request = tuple[str, str, dict[str, Any] | None]

WELCOME = {"project": "getting-started", "template": "welcome", "data": {"name": "SDK Demo"}}
INVOICE = {
    "project": "billing",
    "template": "invoice",
    "data": {"invoiceNumber": "INV-001", "total": 1280},
}
DOWNLOAD: Request = ("GET", "/storage/7c2e9a41-5b3d-4f8e-a1c6-2d9b0e4f7a53.pdf", None)
#: SHA-256 of `abc`, the content of the `invoice.pdf` the verify example reads.
ABC_SHA256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def _render(body: dict[str, Any]) -> Request:
    return ("POST", "/v1/render", body)


def _document(method: str, suffix: str = "", body: dict[str, Any] | None = None) -> Request:
    return (method, f"/v1/documents/{DOCUMENT_ID}{suffix}", body)


@dataclass(frozen=True)
class Run:
    file: str
    answers: tuple[Answer, ...] = ()
    requests: tuple[Request, ...] = ()
    #: A pattern the whole standard output matches; `None` leaves it unchecked.
    output: str | None = None
    raises: str | None = None
    idempotency_key: str | None = None
    #: Seconds httpx gives the first request.
    attempt_timeout: float | None = None


RENDERED = (_render(INVOICE), DOWNLOAD)
TIMED_OUT = (_render(INVOICE),) * 3

RUNS = [
    # The per-method examples of the reference pages.
    Run("auth_whoami.py", ("auth.whoami.ok",), (("GET", "/v1/me", None),)),
    Run("documents_delete.py", ("documents.delete.ok",), (_document("DELETE"),)),
    Run("documents_get.py", ("documents.get.ok", PDF), (_document("GET"), DOWNLOAD)),
    Run("documents_preview.py", ("documents.preview.ok",), (_document("GET", "/preview"),)),
    Run("documents_proof.py", ("documents.proof.ok",), (_document("GET", "/proof"),)),
    Run(
        "documents_thumbnails.py",
        ("documents.thumbnails.ok",),
        (
            _document(
                "POST",
                "/thumbnails",
                {"thumbnails": {"width": 840, "format": "png", "pages": [1, 2]}},
            ),
        ),
    ),
    Run(
        "documents_verify.py",
        ("documents.verify.ok",) * 3,
        (("POST", "/v1/integrity/verify", {"sha256": ABC_SHA256}),) * 3,
    ),
    Run("poli_page_constructor.py"),
    Run(
        "render_document.py",
        ("render.document.ok", PDF),
        (_render({**INVOICE, "metadata": {"customerId": "cust_42"}}), DOWNLOAD),
    ),
    Run("render_pdf.py", ("render.pdf.ok",), RENDERED),
    Run("render_pdf_stream.py", ("render.pdf-stream.ok",), RENDERED),
    Run(
        "render_preview.py",
        ("render.preview.ok",),
        (
            (
                "POST",
                "/v1/preview",
                {"project": "billing", "template": "invoice", "data": {"invoiceNumber": "INV-001"}},
            ),
        ),
    ),
    Run("render_to_file.py", ("render.pdf.ok",), RENDERED),
    # The snippets of the guide pages.
    Run("docs/quick_start.py", ("render.pdf.ok",), (_render(WELCOME), DOWNLOAD)),
    Run("docs/quick_start_write_file.py", ("render.pdf.ok",), (_render(WELCOME), DOWNLOAD)),
    Run("docs/cancellation_sync_timeout.py", ("render.pdf.ok",), RENDERED, output=""),
    Run(
        "docs/cancellation_sync_timeout.py",
        (TIMEOUT,),
        (_render(INVOICE),),
        output="render took longer than 5 seconds\n",
    ),
    Run("docs/cancellation_async_deadline.py", ("render.pdf.ok",), RENDERED),
    Run(
        "docs/cancellation_async_deadline.py",
        (HANG,),
        (_render(INVOICE),),
        raises="TimeoutError",
    ),
    Run("docs/cancellation_example.py", ("render.pdf.ok",), RENDERED, output=""),
    Run("docs/cancellation_example.py", (TIMEOUT,) * 3, TIMED_OUT, output="cancelled\n"),
    Run("docs/cancellation_example.py", (HANG,), (_render(INVOICE),), output="cancelled\n"),
    Run(
        "docs/errors_hierarchy.py",
        ("error.render.pdf.400.empty-document",),
        (_render({"project": "billing", "template": "invoice", "data": {}}),),
        output=r"EMPTY_DOCUMENT req_\S+_1 EMPTY_DOCUMENT from case \S+\n",
    ),
    Run(
        "docs/errors_example.py",
        ("error.render.pdf.429.quota-exceeded",),
        (_render(INVOICE),),
        output="",
    ),
    Run(
        "docs/errors_example.py",
        ("error.render.pdf.400.empty-document",),
        (_render(INVOICE),),
        output=r"render failed: EMPTY_DOCUMENT \(req_\S+_1\)\n",
        raises="BadRequestError",
    ),
    Run("docs/observability_logging.py", output=""),
    Run(
        "docs/observability_httpx.py",
        ("render.pdf.ok",),
        RENDERED,
        output=(
            r"→ POST http://poli\.test/v1/render\n← 200 in \d+ms\n"
            r"→ GET http://poli\.test/storage/\S+\n← 200 in \d+ms\n"
        ),
        attempt_timeout=60.0,
    ),
    Run(
        "docs/observability_hooks.py",
        ("error.render.pdf.503.publish-in-progress",),
        TIMED_OUT,
        output=(
            r"↻ retry attempt=2 in 1000 ms: PUBLISH_IN_PROGRESS\n"
            r"↻ retry attempt=3 in 1000 ms: PUBLISH_IN_PROGRESS\n"
            r"✗ PUBLISH_IN_PROGRESS req_\S+_3: PUBLISH_IN_PROGRESS from case \S+\n"
        ),
        raises="InternalServerError",
    ),
    Run("docs/retries_disabled.py"),
    Run(
        "docs/retries_idempotency_key.py",
        ("render.pdf.ok",),
        RENDERED,
        idempotency_key="invoice-INV-001-v1",
    ),
    Run("docs/retries_example.py", ("render.pdf.ok",), RENDERED),
]


@pytest.fixture(scope="module")
def cases() -> dict[str, list[dict[str, Any]]]:
    path = os.environ.get("POLI_CONTRACT")
    if not path:
        pytest.fail("POLI_CONTRACT is not set: see tests/test_contract.py")
    return {case["id"]: case.get("responses", []) for case in _load_contract(path)["cases"]}


@pytest.fixture(autouse=True)
def example_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The key and URL the examples read, a scratch directory, and no real waits."""
    monkeypatch.setenv("POLI_PAGE_API_KEY", "pp_sandbox_00000000000000000000000000000000")
    monkeypatch.setenv("POLI_PAGE_BASE_URL", BASE_URL)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "invoice.pdf").write_bytes(b"abc")

    async def no_async_wait(*args: float) -> None:
        pass

    # The backoff between attempts, and the rest of a deadline that a timeout cut short.
    for name in ("sleep_at_least", "wait_out_timeout"):
        monkeypatch.setattr(f"poli_page._client.{name}", lambda *args: None)
        monkeypatch.setattr(f"poli_page._async_client.async_{name}", no_async_wait)
    logger = logging.getLogger("poli_page")
    level = logger.level
    yield
    logger.setLevel(level)


def _response(step: dict[str, Any]) -> httpx.Response:
    headers, content = _answer_parts(step, BASE_URL)
    return httpx.Response(step["status"], headers=headers, content=content)


async def _never_answer() -> httpx.Response:
    await asyncio.sleep(5)
    raise AssertionError("no deadline cut the attempt")


def _steps(
    answers: tuple[Answer, ...], cases: dict[str, list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    for answer in answers:
        if isinstance(answer, str):
            steps.extend(cases[answer])
        elif isinstance(answer, tuple):
            steps.append(cases[answer[0]][answer[1]])
        else:
            steps.append(answer)
    return steps


@pytest.mark.parametrize("run", RUNS, ids=lambda run: run.file)
def test_example_runs(
    run: Run,
    cases: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if HANG in run.answers:
        wait_for = asyncio.wait_for
        # The example's own deadline, shortened so the test does not wait it out.
        monkeypatch.setattr(asyncio, "wait_for", lambda aw, timeout: wait_for(aw, 0.05))
    steps = _steps(run.answers, cases)
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response | Awaitable[httpx.Response]:
        sent.append(request)
        step = steps[len(sent) - 1]
        if step == HANG:
            return _never_answer()
        if step == TIMEOUT:
            raise httpx.ReadTimeout("timed out", request=request)
        return _response(step)

    raised: str | None = None
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(side_effect=answer)
        try:
            runpy.run_path(str(EXAMPLES_DIR / run.file), run_name="__main__")
        except Exception as err:
            if run.raises is None:
                raise
            raised = type(err).__name__

    assert raised == run.raises
    assert [
        (r.method, r.url.path, json.loads(r.content) if r.content else None) for r in sent
    ] == list(run.requests)
    if run.output is not None:
        out = capsys.readouterr().out
        assert re.fullmatch(run.output, out), out
    if run.idempotency_key is not None:
        assert sent[0].headers["Idempotency-Key"] == run.idempotency_key
    if run.attempt_timeout is not None:
        assert sent[0].extensions["timeout"]["read"] == run.attempt_timeout


def test_logging_example_shows_the_sdk_info_records(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # pytest's own root handlers would make `basicConfig` a no-op.
    with monkeypatch.context() as patch:
        patch.setattr(logging.root, "handlers", [])
        runpy.run_path(str(EXAMPLES_DIR / "docs/observability_logging.py"))
        logging.getLogger("poli_page").info("retrying")
    assert "INFO:poli_page:retrying" in capsys.readouterr().err


def test_every_example_has_a_run() -> None:
    files = {path.relative_to(EXAMPLES_DIR).as_posix() for path in EXAMPLES_DIR.rglob("*.py")}
    assert files == {run.file for run in RUNS}
