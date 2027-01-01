"""Public type surface (plan §9).

Inputs use `TypedDict` with `Required[...]` / `NotRequired[...]` (PEP 655,
stdlib since Python 3.11). Outputs use frozen dataclasses with `slots=True`.
Enums use `Literal[...]` so callers can pass string literals; equivalent
`StrEnum` exports may be added later without breaking the literal form.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, NotRequired, Required, TypedDict

from poli_page._errors import PoliPageError

if TYPE_CHECKING:
    from poli_page._async_client import AsyncPoliPage
    from poli_page._client import PoliPage

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

PageFormat = Literal[
    "A3",
    "A4",
    "A5",
    "A6",
    "B4",
    "B5",
    "Letter",
    "Legal",
    "Tabloid",
    "Executive",
    "Statement",
    "Folio",
]

Orientation = Literal["portrait", "landscape"]

Environment = str
"""Name of the environment a document was rendered in, as the API returns it.

Any name an organization creates (`sandbox`, `live`, `staging`, ...); the SDK
passes it through unchanged. A key carries its environment (`pp_{env}_...`),
so the SDK never sends one.
"""

# ---------------------------------------------------------------------------
# Render inputs (plan §9.1)
# ---------------------------------------------------------------------------

RenderMetadata = Mapping[str, str | int | float | bool]
"""Free-form caller metadata. Primitives only — no nested objects or arrays."""


class RenderInput(TypedDict, total=False):
    """Render a stored project + template by slug.

    The render uses the project's copy published in the API key's environment.
    Only `project`, `template`, `data`, `metadata`, `format`, `orientation` and
    `locale` reach the request body; any other key is dropped.
    `idempotency_key` becomes the `Idempotency-Key` header and `timeout` is a
    per-call deadline, in seconds: it bounds each API attempt and the PDF
    download of `render.pdf` / `render.pdf_stream`, in place of the client's.
    """

    project: Required[str]
    """Slug of the project."""
    template: Required[str]
    """Slug of the template in the project."""
    data: Required[Mapping[str, Any]]
    """Data the template is rendered with; `{}` when it needs none."""
    format: NotRequired[PageFormat]
    """Page format."""
    orientation: NotRequired[Orientation]
    """Page orientation."""
    locale: NotRequired[str]
    """Locale of the render."""
    metadata: NotRequired[RenderMetadata]
    """Free-form caller metadata; primitive values only."""
    idempotency_key: NotRequired[str]
    """Sent as the `Idempotency-Key` header."""
    timeout: NotRequired[float]
    """Per-call deadline in seconds, in place of the client's."""


# ---------------------------------------------------------------------------
# Render outputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """Something a render did silently, in `DocumentDescriptor.diagnostics`."""

    kind: str
    """`clipped`, `missing-asset`, `dropped-font`, `missing-character`, `ignored-attribute` or
    `ignored-style` today; an open set, returned as the API sent it."""
    message: str
    element_id: str | None
    """The id of the element, sent for `clipped`; `None` when not sent."""
    path: str | None
    """The path of the file, sent for `missing-asset` and `dropped-font`; `None` when not sent."""


@dataclass(frozen=True, slots=True)
class DocumentPreviewResult:
    """Result of `client.documents.preview(id)` (spec §6.2) and `client.render.preview(input)`.

    The paginated HTML of a document, stored or just rendered, and its page count.
    """

    html: str
    page_count: int


@dataclass(frozen=True, slots=True)
class IdentityAuth:
    """How the API key authenticated, in `Identity.auth` (`client.auth.whoami()`)."""

    environment: str
    expires_at: str | None
    key_type: str
    mode: str
    projects: list[str] | None
    role: str | None
    service_account: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class IdentityKey:
    """The API key itself, in `Identity.key`. The secret is never returned, only its `preview`."""

    id: str
    name: str
    prefix: str
    preview: str
    created_at: str
    last_used_at: str | None


@dataclass(frozen=True, slots=True)
class IdentityOrg:
    """The organization of the API key, in `Identity.org`."""

    id: str
    name: str
    slug: str
    tier: str
    lifecycle_status: str


@dataclass(frozen=True, slots=True)
class Identity:
    """Result of `client.auth.whoami()` (`GET /v1/me`): the identity of the API key.

    Fields the SDK does not know (such as the API's `user`) are dropped.
    """

    auth: IdentityAuth
    key: IdentityKey
    org: IdentityOrg


@dataclass(frozen=True, slots=True)
class Thumbnail:
    """A single page thumbnail returned by `documents.thumbnails` (spec §6.3)."""

    page: int
    width: int
    height: int
    content_type: str
    data: str
    """Base64-encoded image bytes."""


class ThumbnailOptions(TypedDict, total=False):
    """Options for `client.documents.thumbnails(id, options)` (spec §6.3).

    Every option is optional and an unset one is not sent; the API applies its
    defaults (short side 400, `jpeg`) and checks the bounds (400 `VALIDATION_ERROR`).
    """

    short_side: NotRequired[int]
    """Short side of each page in pixels, whatever its orientation, 50-2000."""
    width: NotRequired[int]
    """Deprecated: use `short_side`. The API refuses both together."""
    format: NotRequired[Literal["jpeg", "webp", "png"]]
    """Image format; the API's default is `jpeg`."""
    quality: NotRequired[int]
    """Image quality 1-100, `jpeg` only."""
    pages: NotRequired[list[int]]
    """Generate only these pages (1-based)."""


@dataclass(frozen=True, slots=True)
class DocumentProofDocument:
    """The document a proof is about (spec §7.7)."""

    id: str
    organization_id: str
    project_id: str | None
    """`None` once the project is deleted or moved."""
    project_slug: str | None
    template_slug: str | None
    environment: Environment
    created_at: str
    page_count: int
    size_bytes: int
    format: str
    state: str
    """`available`, `deleted` or `expired` today; an open set, returned as the API sent it."""


@dataclass(frozen=True, slots=True)
class DocumentProofHashes:
    """The hashes recorded when the document was generated (spec §7.7)."""

    pdf_sha256: str
    """SHA-256 of the PDF, 64 lowercase hex characters."""
    data_sha256: str | None
    """Hash of the render's `data` in canonical form, when recorded."""
    bundle_hash: str | None
    """Hash of the template bundle, when recorded."""


@dataclass(frozen=True, slots=True)
class DocumentProof:
    """The proof of a document's generation (spec §7.7).

    Only the fields below are kept: a field the SDK does not know is dropped (the
    `jws` of `DocumentProofResult` still holds it). `type` and `version` are
    returned as the API sent them.
    """

    iss: str
    iat: int
    """Issue time, seconds since the epoch."""
    type: str
    version: int
    document: DocumentProofDocument
    hashes: DocumentProofHashes
    engine_version: str | None


@dataclass(frozen=True, slots=True)
class DocumentProofResult:
    """Result of `client.documents.proof(id)` (spec §7.7)."""

    proof: DocumentProof
    jws: str
    """The same payload signed by Poli Page, as a compact JWS (ES256), not verified by the SDK."""


@dataclass(frozen=True, slots=True)
class IntegrityMatch:
    """A stored document whose PDF has the hash given to `documents.verify` (spec §7.8)."""

    document_id: str
    project_slug: str | None
    template_slug: str | None
    environment: Environment
    created_at: str
    state: str
    """`available`, `deleted` or `expired` today; an open set, returned as the API sent it."""


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """Result of `documents.verify` and its two local helpers (spec §7.8)."""

    matches: list[IntegrityMatch]
    """Newest first; an empty list when no document has this hash."""


@dataclass(slots=True, kw_only=True)
class _DocumentDescriptorBase:
    """Wire-shape fields shared by the sync and async descriptors.

    Internal — callers should type-hint with `DocumentDescriptor` (sync) or
    `AsyncDocumentDescriptor` (async).
    """

    document_id: str
    organization_id: str
    project_id: str | None
    project_slug: str | None
    template_id: str | None
    template_slug: str | None
    environment: Environment
    api_key_id: str | None
    format: PageFormat
    orientation: Orientation | None
    locale: str | None
    page_count: int
    size_bytes: int
    sha256: str | None = None
    """SHA-256 of the PDF, 64 lowercase hex characters; `None` when the API does not send it."""
    created_at: str
    metadata: RenderMetadata
    presigned_pdf_url: str
    expires_at: str
    delete_after: str | None = None
    """ISO 8601 time from which the document is deleted; `None` for a permanent document or
    when the API does not send it. The SDK never compares it with its own clock: a deleted
    document is the API's `410 DOCUMENT_GONE`."""
    storage: str | None = None
    """How the document is kept: `"ephemeral"` or `"permanent"` today, an open set (an
    unknown value is returned as is); `None` when the API does not send it."""
    diagnostics: list[Diagnostic] | None = None
    """What the render did silently, an empty list when nothing; `None` when the API does not
    send it, as on `documents.get`."""


_NO_CLIENT_MESSAGE = (
    "Descriptor was not constructed by a Poli Page client; cannot download. "
    "Use client.render.document(...) or client.documents.get(...)."
)


@dataclass(slots=True, kw_only=True)
class DocumentDescriptor(_DocumentDescriptorBase):
    """Stored document returned by sync `render.document` / `documents.get`.

    Wire fields snake-cased; `download_pdf()` fetches the bytes from
    `presigned_pdf_url`. The URL has a 15-minute TTL — if it expired,
    refresh via `documents.get(id)`.
    """

    # Private SDK transport reference. Excluded from `repr()` and equality so
    # descriptors with identical wire fields compare equal even when produced
    # by different client instances.
    _client: PoliPage | None = field(default=None, repr=False, compare=False)

    def download_pdf(self) -> bytes:
        """Fetch the PDF bytes (sync) from `presigned_pdf_url`.

        The client's `timeout` bounds the whole download. Raises
        `PoliPageError(code='DOWNLOAD_FAILED')` on a non-2xx, a network failure
        or the timeout. The S3 status (when present) is exposed via `err.status`.
        """
        if self._client is None:
            raise PoliPageError(_NO_CLIENT_MESSAGE, code="invalid_options")
        return self._client._fetch_bytes(self.presigned_pdf_url)  # pyright: ignore[reportPrivateUsage]


@dataclass(slots=True, kw_only=True)
class AsyncDocumentDescriptor(_DocumentDescriptorBase):
    """Stored document returned by async `render.document` / `documents.get`.

    Identical wire fields to `DocumentDescriptor`; `download_pdf()` is async.
    """

    _client: AsyncPoliPage | None = field(default=None, repr=False, compare=False)

    async def download_pdf(self) -> bytes:
        """Fetch the PDF bytes (async) from `presigned_pdf_url`.

        The client's `timeout` bounds the whole download, as for the sync form.
        """
        if self._client is None:
            raise PoliPageError(_NO_CLIENT_MESSAGE, code="invalid_options")
        return await self._client._fetch_bytes(self.presigned_pdf_url)  # pyright: ignore[reportPrivateUsage]


# ---------------------------------------------------------------------------
# Hooks (plan §10.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RequestEvent:
    """Event passed to the `on_request` hook before each HTTP attempt."""

    method: str
    """HTTP verb: 'GET', 'POST', 'DELETE'."""

    url: str
    """Fully-qualified request URL (base_url + path)."""

    attempt: int
    """1-based attempt number. 1 = initial; 2 = first retry; etc."""


@dataclass(frozen=True, slots=True)
class ResponseEvent:
    """Event passed to the `on_response` hook after a successful (2xx) response."""

    status: int
    """HTTP status code (always 2xx — non-2xx fires `on_error`/`on_retry` instead)."""

    request_id: str | None
    """Server-issued `x-request-id` header value, if present."""

    duration_ms: float
    """Wall-clock round-trip time for the underlying httpx call, in milliseconds."""


@dataclass(frozen=True, slots=True)
class RetryEvent:
    """Event passed to the `on_retry` hook before each retry sleep."""

    attempt: int
    """1-based; the attempt about to be made (2 = first retry)."""

    delay_ms: float
    """The sleep duration before this attempt, in milliseconds (D3 / Plan 0)."""

    reason: PoliPageError
    """The error that triggered the retry."""


OnRequest = Callable[[RequestEvent], None]
OnResponse = Callable[[ResponseEvent], None]
OnRetry = Callable[[RetryEvent], None]
OnError = Callable[[PoliPageError], None]
