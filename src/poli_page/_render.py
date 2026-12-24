"""`render.*` namespaces — sync and async (plan §3.1, §5).

Two parallel classes: `RenderSync` consumes `PoliPage._request_json` and
`_fetch_bytes`; `RenderAsync` does the same with `await`. The spec
methods (`pdf`, `pdf_stream`, `document`, `preview`) appear on both with identical
signatures modulo `async def` / `await`.

Every render targets a stored project + template; input without a `project`
is rejected locally before any HTTP call.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING, Any, cast

import httpx

from poli_page._constants import (
    HEADER_DOCUMENT_PAGE_COUNT,
    MESSAGE_PROJECT_REQUIRED,
    PATH_PREVIEW,
    PATH_RENDER,
)
from poli_page._errors import PoliPageError
from poli_page._transport import RENDER_WIRE_FIELDS, from_wire, parse_page_count, to_wire
from poli_page.types import (
    AsyncDocumentDescriptor,
    Diagnostic,
    DocumentDescriptor,
    DocumentPreviewResult,
    Orientation,
    PageFormat,
    RenderInput,
    RenderMetadata,
)

if TYPE_CHECKING:
    from poli_page._async_client import AsyncPoliPage
    from poli_page._client import PoliPage


# ---------------------------------------------------------------------------
# Sync namespace
# ---------------------------------------------------------------------------


class RenderSync:
    """Implements `client.render` for the sync client."""

    def __init__(self, client: PoliPage) -> None:
        self._client = client

    def document(self, input: RenderInput) -> DocumentDescriptor:
        """Render a PDF, store it server-side, return the descriptor (spec §5.2)."""
        _require_project_mode(input)
        idempotency_key = input.get("idempotency_key")
        timeout = input.get("timeout")
        body = to_wire(input, RENDER_WIRE_FIELDS)
        raw = self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "POST", PATH_RENDER, body=body, idempotency_key=idempotency_key, timeout=timeout
        )
        return _build_descriptor(self._client, raw)

    def preview(self, input: RenderInput) -> DocumentPreviewResult:
        """Render paginated HTML and its page count, without storing anything.

        Takes the same input as `document` (`project` required, rejected locally
        otherwise). Wire response is `text/html`; page count rides the
        `X-Document-Page-Count` header (`0` when missing or unparseable).
        """
        _require_project_mode(input)
        response = self._client._request(  # pyright: ignore[reportPrivateUsage]
            "POST",
            PATH_PREVIEW,
            body=to_wire(input, RENDER_WIRE_FIELDS),
            idempotency_key=input.get("idempotency_key"),
            timeout=input.get("timeout"),
        )
        return _build_preview(response)

    def pdf(self, input: RenderInput) -> bytes:
        """Render a PDF and return its raw bytes (two HTTP calls: render + download).

        The download is bounded as a whole by the call's `timeout`, else the client's.
        """
        descriptor = self.document(input)
        return self._client._fetch_bytes(  # pyright: ignore[reportPrivateUsage]
            descriptor.presigned_pdf_url, input.get("timeout")
        )

    def pdf_stream(self, input: RenderInput) -> _PdfStreamContext:
        """Render a PDF and return a streaming context manager.

        The call's `timeout`, else the client's, bounds the wait for the first byte of the
        download, counted from its start, and each gap between two chunks, not the whole
        download.
        """
        descriptor = self.document(input)
        return _PdfStreamContext(self._client, descriptor.presigned_pdf_url, input.get("timeout"))


# ---------------------------------------------------------------------------
# Async namespace
# ---------------------------------------------------------------------------


class RenderAsync:
    """Implements `client.render` for the async client."""

    def __init__(self, client: AsyncPoliPage) -> None:
        self._client = client

    async def document(self, input: RenderInput) -> AsyncDocumentDescriptor:
        _require_project_mode(input)
        idempotency_key = input.get("idempotency_key")
        timeout = input.get("timeout")
        body = to_wire(input, RENDER_WIRE_FIELDS)
        raw = await self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "POST", PATH_RENDER, body=body, idempotency_key=idempotency_key, timeout=timeout
        )
        return _build_async_descriptor(self._client, raw)

    async def preview(self, input: RenderInput) -> DocumentPreviewResult:
        _require_project_mode(input)
        response = await self._client._request(  # pyright: ignore[reportPrivateUsage]
            "POST",
            PATH_PREVIEW,
            body=to_wire(input, RENDER_WIRE_FIELDS),
            idempotency_key=input.get("idempotency_key"),
            timeout=input.get("timeout"),
        )
        return _build_preview(response)

    async def pdf(self, input: RenderInput) -> bytes:
        descriptor = await self.document(input)
        return await self._client._fetch_bytes(  # pyright: ignore[reportPrivateUsage]
            descriptor.presigned_pdf_url, input.get("timeout")
        )

    def pdf_stream(self, input: RenderInput) -> _AsyncPdfStreamCoroutineCM:
        """Return an async-with-able object that fetches the descriptor lazily.

        `async with client.render.pdf_stream(input) as chunks:` — the
        `POST /v1/render` happens on entry, followed by the streaming GET
        against `presigned_pdf_url`. The missing-`project` check also runs at
        `__aenter__` time (await is needed to surface PoliPageError).
        """
        return _AsyncPdfStreamCoroutineCM(self._client, input)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _require_project_mode(input: RenderInput) -> None:
    """Reject input without a `project` before any HTTP call.

    Mirrors the API's `PROJECT_REQUIRED_FOR_DOCUMENT` error locally so the
    SDK fails fast without an HTTP round trip.
    """
    if not input.get("project"):
        raise PoliPageError(MESSAGE_PROJECT_REQUIRED, code="PROJECT_REQUIRED_FOR_DOCUMENT")


def _build_preview(response: httpx.Response) -> DocumentPreviewResult:
    return DocumentPreviewResult(
        html=response.text,
        page_count=parse_page_count(response.headers.get(HEADER_DOCUMENT_PAGE_COUNT)),
    )


def _descriptor_init_kwargs(raw: dict[str, Any]) -> dict[str, Any]:
    """Extract the wire-shape kwargs both descriptor flavours expect."""
    snake = from_wire(raw)
    return {
        "document_id": cast(str, snake["document_id"]),
        "organization_id": cast(str, snake["organization_id"]),
        "project_id": cast("str | None", snake.get("project_id")),
        "project_slug": cast("str | None", snake.get("project_slug")),
        "template_id": cast("str | None", snake.get("template_id")),
        "template_slug": cast("str | None", snake.get("template_slug")),
        "environment": cast(str, snake["environment"]),
        "api_key_id": cast("str | None", snake.get("api_key_id")),
        "format": cast(PageFormat, snake["format"]),
        "orientation": cast(Orientation | None, snake.get("orientation")),
        "locale": cast("str | None", snake.get("locale")),
        "page_count": cast(int, snake["page_count"]),
        "size_bytes": cast(int, snake["size_bytes"]),
        # An API older than 0.19 does not send `sha256`.
        "sha256": cast("str | None", snake.get("sha256")),
        "created_at": cast(str, snake["created_at"]),
        "metadata": cast(RenderMetadata, snake.get("metadata") or {}),
        "presigned_pdf_url": cast(str, snake["presigned_pdf_url"]),
        "expires_at": cast(str, snake["expires_at"]),
        # An API older than 0.26 sends neither: both read as None, never a default.
        "delete_after": cast("str | None", snake.get("delete_after")),
        "storage": cast("str | None", snake.get("storage")),
        # `documents.get` and an older API send none: None, never an empty list.
        "diagnostics": _parse_diagnostics(snake.get("diagnostics")),
    }


def _parse_diagnostics(raw: list[dict[str, Any]] | None) -> list[Diagnostic] | None:
    if raw is None:
        return None
    return [
        Diagnostic(
            kind=item["kind"],
            message=item["message"],
            element_id=item.get("elementId"),
            path=item.get("path"),
        )
        for item in raw
    ]


def _build_descriptor(client: PoliPage, raw: dict[str, Any]) -> DocumentDescriptor:
    return DocumentDescriptor(**_descriptor_init_kwargs(raw), _client=client)


def _build_async_descriptor(client: AsyncPoliPage, raw: dict[str, Any]) -> AsyncDocumentDescriptor:
    return AsyncDocumentDescriptor(**_descriptor_init_kwargs(raw), _client=client)


# ---------------------------------------------------------------------------
# Streaming context managers
# ---------------------------------------------------------------------------


class _PdfStreamContext:
    """Sync streaming wrapper for `render.pdf_stream` (plan §5.6).

    Connection or non-2xx errors at `__enter__` surface as
    `PoliPageError(code='DOWNLOAD_FAILED')`; the underlying response is
    closed unconditionally on `__exit__`.
    """

    __slots__ = ("_client", "_stream_cm", "_timeout", "_url")

    def __init__(self, client: PoliPage, url: str, timeout: float | None = None) -> None:
        self._client = client
        self._url = url
        self._timeout = timeout
        self._stream_cm: object | None = None

    def __enter__(self) -> Iterator[bytes]:
        cm = self._client._stream_bytes(self._url, self._timeout)  # pyright: ignore[reportPrivateUsage]
        self._stream_cm = cm
        return cm.__enter__()

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._stream_cm is not None:
            self._stream_cm.__exit__(exc_type, exc, tb)  # type: ignore[attr-defined]
            self._stream_cm = None


class _AsyncPdfStreamCoroutineCM:
    """Async streaming wrapper for `render.pdf_stream`.

    Single class composes the `POST /v1/render` (to fetch the descriptor)
    with the streaming GET against `presigned_pdf_url`. Both happen on
    `__aenter__` so the missing-`project` check also surfaces there.
    """

    __slots__ = ("_client", "_input", "_stream_cm")

    def __init__(self, client: AsyncPoliPage, input: RenderInput) -> None:
        self._client = client
        self._input = input
        self._stream_cm: object | None = None

    async def __aenter__(self) -> AsyncIterator[bytes]:
        _require_project_mode(self._input)
        idempotency_key = self._input.get("idempotency_key")
        timeout = self._input.get("timeout")
        body = to_wire(self._input, RENDER_WIRE_FIELDS)
        raw = await self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "POST", PATH_RENDER, body=body, idempotency_key=idempotency_key, timeout=timeout
        )
        descriptor = _build_async_descriptor(self._client, raw)
        cm = self._client._stream_bytes(  # pyright: ignore[reportPrivateUsage]
            descriptor.presigned_pdf_url, timeout
        )
        self._stream_cm = cm
        return await cm.__aenter__()

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._stream_cm is not None:
            await self._stream_cm.__aexit__(exc_type, exc, tb)  # type: ignore[attr-defined]
            self._stream_cm = None
