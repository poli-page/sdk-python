"""`documents.*` namespaces — sync and async (spec §6, plan §3.1).

Three endpoint shapes meet here:
- JSON in + JSON out: `get`, `thumbnails`, `proof`, `verify`
- Empty in + text/html out + `X-Document-Page-Count` header: `preview`
- Empty in + no body: `delete`

The thumbnails wire format wraps the set options under a `thumbnails` key on
the request body (`{}` when none is set) and unwraps `{thumbnails: [...]}` on
the response.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import stat
from typing import TYPE_CHECKING, Any, cast

from poli_page._constants import (
    HEADER_DOCUMENT_PAGE_COUNT,
    MESSAGE_IO_READ_ERROR,
    PATH_INTEGRITY_VERIFY,
    path_document,
    path_document_preview,
    path_document_proof,
    path_document_thumbnails,
)
from poli_page._errors import PoliPageError
from poli_page._transport import THUMBNAIL_WIRE_FIELDS, to_wire
from poli_page.types import (
    AsyncDocumentDescriptor,
    DocumentDescriptor,
    DocumentPreviewResult,
    DocumentProof,
    DocumentProofDocument,
    DocumentProofHashes,
    DocumentProofResult,
    IntegrityMatch,
    Thumbnail,
    ThumbnailOptions,
    VerifyResult,
)

if TYPE_CHECKING:
    from poli_page._async_client import AsyncPoliPage
    from poli_page._client import PoliPage


# ---------------------------------------------------------------------------
# Sync namespace
# ---------------------------------------------------------------------------


class DocumentsSync:
    """Implements `client.documents` for the sync client."""

    def __init__(self, client: PoliPage) -> None:
        self._client = client

    def get(self, id: str) -> DocumentDescriptor:
        raw = self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "GET", path_document(id), body=None, idempotency_key=None
        )
        from poli_page._render import (
            _build_descriptor,  # pyright: ignore[reportPrivateUsage]
        )

        return _build_descriptor(self._client, raw)

    def preview(self, id: str) -> DocumentPreviewResult:
        """Retrieve stored paginated HTML + page count (spec §6.2).

        Wire response is `text/html`; page count rides the
        `X-Document-Page-Count` header. Missing or unparseable header →
        `page_count=0` (port Node's `documents.ts` NaN-tolerant fix).
        """
        response = self._client._request(  # pyright: ignore[reportPrivateUsage]
            "GET", path_document_preview(id), body=None, idempotency_key=None
        )
        return DocumentPreviewResult(
            html=response.text,
            page_count=_parse_page_count(response.headers.get(HEADER_DOCUMENT_PAGE_COUNT)),
        )

    def thumbnails(self, id: str, options: ThumbnailOptions | None = None) -> list[Thumbnail]:
        """Generate per-page thumbnails (spec §6.3).

        Every option is optional: the request body wraps the set ones as
        `{thumbnails: <options>}`, or is `{}` when none is set. The response
        unwraps `{thumbnails: [...]}`.
        """
        timeout, body = _thumbnails_request(options)
        raw = self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "POST", path_document_thumbnails(id), body=body, idempotency_key=None, timeout=timeout
        )
        items = cast(list[dict[str, object]], raw["thumbnails"])
        return [_make_thumbnail(item) for item in items]

    def delete(self, id: str) -> None:
        """Soft-delete a stored document.

        Idempotent: the API answers `204` for an already-deleted document too.
        """
        self._client._request(  # pyright: ignore[reportPrivateUsage]
            "DELETE", path_document(id), body=None, idempotency_key=None
        )

    def proof(self, id: str) -> DocumentProofResult:
        """Retrieve the proof of a document's generation (spec §7.7).

        Answers for a deleted or expired document too (`proof.document.state`). The
        SDK does not verify the JWS; a caller that needs it fetches
        `/.well-known/jwks.json` and uses a JOSE library.
        """
        raw = self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "GET", path_document_proof(id), body=None, idempotency_key=None
        )
        return _make_proof_result(raw)

    def verify(self, sha256: str) -> VerifyResult:
        """List the documents whose PDF has this SHA-256 (spec §7.8).

        The value is sent as given: a malformed one gets the API's
        `400 VALIDATION_ERROR`. No match is an empty list.
        """
        raw = self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "POST", PATH_INTEGRITY_VERIFY, body={"sha256": sha256}, idempotency_key=None
        )
        return _make_verify_result(raw)

    def verify_bytes(self, data: bytes | bytearray | memoryview) -> VerifyResult:
        """Hash `data` locally with SHA-256, then `verify` it (spec §7.8).

        Only the bytes given are hashed, so a slice of a larger buffer is
        hashed alone. The bytes are never uploaded.
        """
        return self.verify(_sha256_hex(data))

    def verify_file(self, path: str | os.PathLike[str]) -> VerifyResult:
        """Hash a file locally with SHA-256, then `verify` it (spec §7.8).

        The file is read in chunks, never whole into memory, and never uploaded.
        Only a regular file is read (a symbolic link to one is followed): a
        directory, FIFO, socket or device raises `PoliPageError(code='io_error')`
        before it is opened, as does a file that cannot be read. No request is
        sent in that case.
        """
        return self.verify(_sha256_hex_of_file(path))


# ---------------------------------------------------------------------------
# Async namespace
# ---------------------------------------------------------------------------


class DocumentsAsync:
    """Implements `client.documents` for the async client."""

    def __init__(self, client: AsyncPoliPage) -> None:
        self._client = client

    async def get(self, id: str) -> AsyncDocumentDescriptor:
        raw = await self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "GET", path_document(id), body=None, idempotency_key=None
        )
        from poli_page._render import (
            _build_async_descriptor,  # pyright: ignore[reportPrivateUsage]
        )

        return _build_async_descriptor(self._client, raw)

    async def preview(self, id: str) -> DocumentPreviewResult:
        response = await self._client._request(  # pyright: ignore[reportPrivateUsage]
            "GET", path_document_preview(id), body=None, idempotency_key=None
        )
        return DocumentPreviewResult(
            html=response.text,
            page_count=_parse_page_count(response.headers.get(HEADER_DOCUMENT_PAGE_COUNT)),
        )

    async def thumbnails(self, id: str, options: ThumbnailOptions | None = None) -> list[Thumbnail]:
        timeout, body = _thumbnails_request(options)
        raw = await self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "POST", path_document_thumbnails(id), body=body, idempotency_key=None, timeout=timeout
        )
        items = cast(list[dict[str, object]], raw["thumbnails"])
        return [_make_thumbnail(item) for item in items]

    async def delete(self, id: str) -> None:
        await self._client._request(  # pyright: ignore[reportPrivateUsage]
            "DELETE", path_document(id), body=None, idempotency_key=None
        )

    async def proof(self, id: str) -> DocumentProofResult:
        raw = await self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "GET", path_document_proof(id), body=None, idempotency_key=None
        )
        return _make_proof_result(raw)

    async def verify(self, sha256: str) -> VerifyResult:
        raw = await self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "POST", PATH_INTEGRITY_VERIFY, body={"sha256": sha256}, idempotency_key=None
        )
        return _make_verify_result(raw)

    async def verify_bytes(self, data: bytes | bytearray | memoryview) -> VerifyResult:
        """Hash `data` in a worker thread (the loop stays free), then `verify` it."""
        return await self.verify(await asyncio.to_thread(_sha256_hex, data))

    async def verify_file(self, path: str | os.PathLike[str]) -> VerifyResult:
        """Hash a file in a worker thread, as `async_render_to_file` writes, then `verify` it."""
        return await self.verify(await asyncio.to_thread(_sha256_hex_of_file, path))


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_HASH_CHUNK_BYTES = 1024 * 1024


def _sha256_hex(data: bytes | bytearray | memoryview) -> str:
    """SHA-256 of exactly the bytes of `data`, as 64 lowercase hex characters."""
    view = memoryview(data)
    if not view.c_contiguous:
        # hashlib reads a contiguous buffer only.
        return hashlib.sha256(view.tobytes()).hexdigest()
    return hashlib.sha256(view).hexdigest()


def _read_error(shown: str, exc: OSError) -> PoliPageError:
    """`io_error` for the file `shown`: its own name, then the OS error's own text."""
    reason = f"{shown}: {exc.strerror or str(exc) or type(exc).__name__}"
    return PoliPageError(MESSAGE_IO_READ_ERROR.format(reason=reason), code="io_error")


def _sha256_hex_of_file(path: str | os.PathLike[str]) -> str:
    """SHA-256 of a regular file, read in chunks; any failure is `io_error`, before a request.

    The path's attributes are checked first (`os.stat`, which follows symbolic links) and
    anything that is not a regular file is refused without being opened: opening a FIFO
    would block until a writer appears, past any cancellation.
    """
    shown = os.fspath(path)
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise PoliPageError(
                MESSAGE_IO_READ_ERROR.format(reason=f"{shown}: not a regular file"),
                code="io_error",
            )
        digest = hashlib.sha256()
        with open(path, "rb") as file:
            while chunk := file.read(_HASH_CHUNK_BYTES):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError as exc:
        raise _read_error(shown, exc) from exc


def _make_proof_result(raw: dict[str, Any]) -> DocumentProofResult:
    """Read `{ proof, jws }`, keeping the fields of spec §7.7 only (unknown ones are dropped)."""
    proof = cast(dict[str, Any], raw["proof"])
    document = cast(dict[str, Any], proof["document"])
    hashes = cast(dict[str, Any], proof["hashes"])
    return DocumentProofResult(
        proof=DocumentProof(
            iss=cast(str, proof["iss"]),
            iat=cast(int, proof["iat"]),
            type=cast(str, proof["type"]),
            version=cast(int, proof["version"]),
            document=DocumentProofDocument(
                id=cast(str, document["id"]),
                organization_id=cast(str, document["organizationId"]),
                project_id=cast("str | None", document.get("projectId")),
                project_slug=cast("str | None", document.get("projectSlug")),
                template_slug=cast("str | None", document.get("templateSlug")),
                environment=cast(str, document["environment"]),
                created_at=cast(str, document["createdAt"]),
                page_count=cast(int, document["pageCount"]),
                size_bytes=cast(int, document["sizeBytes"]),
                format=cast(str, document["format"]),
                state=cast(str, document["state"]),
            ),
            hashes=DocumentProofHashes(
                pdf_sha256=cast(str, hashes["pdfSha256"]),
                data_sha256=cast("str | None", hashes.get("dataSha256")),
                bundle_hash=cast("str | None", hashes.get("bundleHash")),
            ),
            engine_version=cast("str | None", proof.get("engineVersion")),
        ),
        jws=cast(str, raw["jws"]),
    )


def _make_verify_result(raw: dict[str, Any]) -> VerifyResult:
    """Read `{ matches }`, keeping the fields of spec §7.8 only."""
    items = cast(list[dict[str, Any]], raw["matches"])
    return VerifyResult(
        matches=[
            IntegrityMatch(
                document_id=cast(str, item["documentId"]),
                project_slug=cast("str | None", item.get("projectSlug")),
                template_slug=cast("str | None", item.get("templateSlug")),
                environment=cast(str, item["environment"]),
                created_at=cast(str, item["createdAt"]),
                state=cast(str, item["state"]),
            )
            for item in items
        ]
    )


def _thumbnails_request(options: ThumbnailOptions | None) -> tuple[float | None, dict[str, Any]]:
    """Return the per-call timeout and the request body for `thumbnails`."""
    opts_dict = cast(dict[str, object], options or {})
    timeout = cast("float | None", opts_dict.get("timeout"))
    wire = to_wire(opts_dict, THUMBNAIL_WIRE_FIELDS)
    return timeout, ({"thumbnails": wire} if wire else {})


def _parse_page_count(header: str | None) -> int:
    if header is None:
        return 0
    try:
        return int(header)
    except ValueError:
        return 0


def _make_thumbnail(raw: dict[str, Any]) -> Thumbnail:
    return Thumbnail(
        page=cast(int, raw["page"]),
        width=cast(int, raw["width"]),
        height=cast(int, raw["height"]),
        content_type=cast(str, raw["contentType"]),
        data=cast(str, raw["data"]),
    )
