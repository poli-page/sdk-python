"""Conformance with the Poli Page API contract (https://github.com/poli-page/api-contract).

CI copies the pinned `contract.json` with the `poli-page/api-contract` action and sets
`POLI_CONTRACT` to its path. Every `kind: "sdk"` case runs against a local HTTP server that
answers the case's `responses` in order and records each request; the test then compares the
recorded requests, the `on_request` / `on_retry` events and the normalized result with the
case's `expect`. Timing is checked as lower bounds, measured on the server. Each case runs
against both clients, `PoliPage` and `AsyncPoliPage`.

Every case must pass: `test_every_case_passed` compares the ids that passed with the ids the
contract lists for this SDK, so it fails after a filtered run that leaves some out.

The census is the mirror's `census/census.py`, downloaded from the commit `api-contract.pin`
names: it compares the public methods, params and error codes that `surface.map` points it to
with the contract, and fails on anything missing or extra.

The reference pages are built from the same contract by `scripts/extract-api/main.py`; the
mirror's `check-consumer.py docs` then checks their coverage.

Locally: `POLI_CONTRACT=/path/to/contract.json pytest`. Without it the module fails.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import email.utils
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from poli_page import (
    APIConnectionError,
    APITimeoutError,
    AsyncPoliPage,
    InvalidResponseError,
    PoliPage,
    PoliPageError,
)
from poli_page._constants import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_RETRIES,
    DEFAULT_RETRY_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    MESSAGE_DOWNLOAD_FAILED,
    MESSAGE_DOWNLOAD_FAILED_NETWORK,
    MESSAGE_DOWNLOAD_FAILED_TIMEOUT,
    MESSAGE_INVALID_OPTIONS,
    MESSAGE_INVALID_RESPONSE,
    MESSAGE_IO_ERROR,
    MESSAGE_IO_READ_ERROR,
    MESSAGE_NETWORK_ERROR,
    MESSAGE_PROJECT_REQUIRED,
    MESSAGE_TIMEOUT,
    NON_RETRYABLE_CODES,
    RETRY_AFTER_CAP_SECONDS,
)
from poli_page.types import (
    AsyncDocumentDescriptor,
    Diagnostic,
    DocumentDescriptor,
    DocumentPreviewResult,
    DocumentProofResult,
    Identity,
    RenderInput,
    RequestEvent,
    RetryEvent,
    Thumbnail,
    ThumbnailOptions,
    VerifyResult,
)

# ---------------------------------------------------------------------------
# Contract format 6 (README of poli-page/api-contract)
# ---------------------------------------------------------------------------

KNOWN_FORMAT_VERSION = 6

#: This SDK's name in `policy.cancellationSdks`.
SDK_NAME = "python"

#: The client's key when a case sets no `apiKey`.
TEST_API_KEY = "pp_sandbox_00000000000000000000000000000000"

#: The `requires` values of a case this test knows. Python rejects an empty `project` itself,
#: so it runs every `localProjectCheck` case.
KNOWN_REQUIREMENTS = (None, "cancellation", "localProjectCheck")

#: Each case runs once per client.
FLAVORS = ("sync", "async")


class ContractError(Exception):
    """The contract file is not something this test can run."""


def _load_contract(path: str) -> dict[str, Any]:
    try:
        parsed: object = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ContractError(f"POLI_CONTRACT={path} cannot be read as JSON: {exc}") from exc
    if not isinstance(parsed, dict) or "formatVersion" not in parsed:
        raise ContractError(f"{path} is not a contract.json: it has no formatVersion")
    contract = cast(dict[str, Any], parsed)
    if contract["formatVersion"] != KNOWN_FORMAT_VERSION:
        raise ContractError(
            f"contract.json formatVersion {contract['formatVersion']!r} is not supported "
            f"(this test reads format {KNOWN_FORMAT_VERSION}): update tests/test_contract.py"
        )
    return contract


# ---------------------------------------------------------------------------
# Normalizations (policy.normalizations): the only rewrites applied to a native result
# ---------------------------------------------------------------------------

#: The normalization ids this file applies; each must be listed in the contract's policy.
NORMALIZATIONS_USED = (
    "N-STATUS-NULL",
    "N-REQID-NULL",
    "N-BYTES",
    "N-DELETE-NULL",
    "N-THUMBS-ARRAY",
    "N-PREVIEW",
    "N-IDENTITY",
    "N-DESCRIPTOR",
    "N-PROOF",
    "N-VERIFY",
    "N-DURATION-MS",
)

#: sdk-specification.md §7.1, the descriptor fields (N-DESCRIPTOR): wire name to attribute.
DESCRIPTOR_FIELDS = {
    "documentId": "document_id",
    "organizationId": "organization_id",
    "projectId": "project_id",
    "projectSlug": "project_slug",
    "templateId": "template_id",
    "templateSlug": "template_slug",
    "environment": "environment",
    "apiKeyId": "api_key_id",
    "format": "format",
    "orientation": "orientation",
    "locale": "locale",
    "pageCount": "page_count",
    "sizeBytes": "size_bytes",
    "sha256": "sha256",
    "createdAt": "created_at",
    "metadata": "metadata",
    "presignedPdfUrl": "presigned_pdf_url",
    "expiresAt": "expires_at",
    "deleteAfter": "delete_after",
    "storage": "storage",
}

#: sdk-specification.md §7.7, the proof fields (N-PROOF): wire name to attribute.
PROOF_FIELDS = {
    "iss": "iss",
    "iat": "iat",
    "type": "type",
    "version": "version",
    "engineVersion": "engine_version",
}
PROOF_DOCUMENT_FIELDS = {
    "id": "id",
    "organizationId": "organization_id",
    "projectId": "project_id",
    "projectSlug": "project_slug",
    "templateSlug": "template_slug",
    "environment": "environment",
    "createdAt": "created_at",
    "pageCount": "page_count",
    "sizeBytes": "size_bytes",
    "format": "format",
    "state": "state",
}
PROOF_HASHES_FIELDS = {
    "pdfSha256": "pdf_sha256",
    "dataSha256": "data_sha256",
    "bundleHash": "bundle_hash",
}

#: sdk-specification.md §7.8, the match fields (N-VERIFY): wire name to attribute.
MATCH_FIELDS = {
    "documentId": "document_id",
    "projectSlug": "project_slug",
    "templateSlug": "template_slug",
    "environment": "environment",
    "createdAt": "created_at",
    "state": "state",
}

#: sdk-specification.md §7.9, the identity fields (N-IDENTITY): wire name to attribute.
IDENTITY_AUTH_FIELDS = {
    "environment": "environment",
    "expiresAt": "expires_at",
    "keyType": "key_type",
    "mode": "mode",
    "projects": "projects",
    "role": "role",
    "serviceAccount": "service_account",
}
IDENTITY_KEY_FIELDS = {
    "id": "id",
    "name": "name",
    "prefix": "prefix",
    "preview": "preview",
    "createdAt": "created_at",
    "lastUsedAt": "last_used_at",
}
IDENTITY_ORG_FIELDS = {
    "id": "id",
    "name": "name",
    "slug": "slug",
    "tier": "tier",
    "lifecycleStatus": "lifecycle_status",
}


def _pick(value: object, fields: Mapping[str, str]) -> dict[str, Any]:
    """The attributes of `value` named in `fields`, under their wire names (§2 naming)."""
    return {wire: getattr(value, attr) for wire, attr in fields.items()}


def _proof_result(value: DocumentProofResult) -> dict[str, Any]:
    """N-PROOF."""
    proof = _pick(value.proof, PROOF_FIELDS)
    proof["document"] = _pick(value.proof.document, PROOF_DOCUMENT_FIELDS)
    proof["hashes"] = _pick(value.proof.hashes, PROOF_HASHES_FIELDS)
    return {"proof": proof, "jws": value.jws}


def _verify_result(value: VerifyResult) -> dict[str, Any]:
    """N-VERIFY."""
    return {"matches": [_pick(match, MATCH_FIELDS) for match in value.matches]}


def _descriptor(value: DocumentDescriptor | AsyncDocumentDescriptor) -> dict[str, Any]:
    """N-DESCRIPTOR, with the attributes under their wire names (§2 naming).

    A `None` `storage`, which the API never sends, is left out, and a `None` `deleteAfter`
    with it. A `None` `diagnostics`, or `elementId` or `path` of an entry, is left out.
    """
    descriptor = _pick(value, DESCRIPTOR_FIELDS)
    if descriptor["storage"] is None:
        del descriptor["storage"]
        if descriptor["deleteAfter"] is None:
            del descriptor["deleteAfter"]
    if value.diagnostics is not None:
        descriptor["diagnostics"] = [_diagnostic(d) for d in value.diagnostics]
    return descriptor


def _diagnostic(value: Diagnostic) -> dict[str, Any]:
    out = {"kind": value.kind, "message": value.message}
    if value.element_id is not None:
        out["elementId"] = value.element_id
    if value.path is not None:
        out["path"] = value.path
    return out


def _bytes(data: bytes) -> dict[str, Any]:
    """N-BYTES."""
    return {"sha256": hashlib.sha256(data).hexdigest(), "length": len(data)}


def _preview(value: DocumentPreviewResult) -> dict[str, Any]:
    """N-PREVIEW."""
    return {"html": value.html, "pageCount": value.page_count}


def _identity(value: Identity) -> dict[str, Any]:
    """N-IDENTITY: `{ auth, key, org }` with the fields of sdk-specification.md §7.9 only."""
    return {
        "auth": _pick(value.auth, IDENTITY_AUTH_FIELDS),
        "key": _pick(value.key, IDENTITY_KEY_FIELDS),
        "org": _pick(value.org, IDENTITY_ORG_FIELDS),
    }


def _thumbnails(value: list[Thumbnail]) -> list[dict[str, Any]]:
    """N-THUMBS-ARRAY: the SDK already returns the unwrapped list."""
    return [
        {
            "page": t.page,
            "width": t.width,
            "height": t.height,
            "contentType": t.content_type,
            "data": t.data,
        }
        for t in value
    ]


def _normalize_error(err: BaseException) -> dict[str, Any]:
    """N-STATUS-NULL, N-REQID-NULL; anything that is not a PoliPageError shows in the diff."""
    if isinstance(err, PoliPageError):
        return {
            "code": err.code,
            "status": err.status,
            "message": err.message,
            "requestId": err.request_id,
            "retryable": err.is_retryable(),
            "isAuthError": err.is_auth_error(),
            "isRateLimitError": err.is_rate_limit_error(),
            "isValidationError": err.is_validation_error(),
            "isNetworkError": err.is_network_error(),
        }
    return {
        "code": "not a PoliPageError",
        "status": None,
        "message": f"{type(err).__name__}: {err}",
        "requestId": None,
        "retryable": False,
        "isAuthError": False,
        "isRateLimitError": False,
        "isValidationError": False,
        "isNetworkError": False,
    }


# ---------------------------------------------------------------------------
# Placeholders: {{mock}}, {{httpDate+N}}
# ---------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r"\{\{([^}]*)\}\}")
_HTTP_DATE = re.compile(r"^httpDate\+(\d+)$")


def _substitute(value: Any, mock: str) -> Any:
    if isinstance(value, str):

        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name == "mock":
                return mock
            date = _HTTP_DATE.match(name)
            if date:
                # An HTTP-date has whole seconds: round to the nearest one.
                return email.utils.formatdate(round(time.time() + int(date.group(1))), usegmt=True)
            raise ContractError(f"Unknown contract placeholder {{{{{name}}}}}")

        return _PLACEHOLDER.sub(replace, value)
    if isinstance(value, list):
        return [_substitute(item, mock) for item in cast(list[Any], value)]
    if isinstance(value, dict):
        return {key: _substitute(item, mock) for key, item in cast(dict[str, Any], value).items()}
    return value


# ---------------------------------------------------------------------------
# Mock server
# ---------------------------------------------------------------------------


def _answer_parts(step: Mapping[str, Any], mock: str) -> tuple[dict[str, str], bytes | None]:
    """The headers and body a case step answers with."""
    headers = cast(dict[str, str], _substitute(step.get("headers", {}), mock))
    body: bytes | None = None
    if "json" in step:
        body = json.dumps(_substitute(step["json"], mock)).encode()
        if not any(name.lower() == "content-type" for name in headers):
            headers["Content-Type"] = "application/json"
    elif "text" in step:
        body = cast(str, step["text"]).encode()
    elif "base64" in step:
        body = base64.b64decode(cast(str, step["base64"]))
    return headers, body


class RecordedRequest:
    __slots__ = ("at", "body", "headers", "method", "path")

    def __init__(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes, at: float
    ) -> None:
        self.method = method
        self.path = path
        #: Lowercased header names.
        self.headers = headers
        self.body = body
        #: `time.perf_counter()` when the request reached the server, in seconds.
        self.at = at


class MockServer:
    """Answers the case's `responses` in order on 127.0.0.1 and records every request."""

    def __init__(self, steps: Sequence[Mapping[str, Any]]) -> None:
        self.steps = steps
        self.requests: list[RecordedRequest] = []
        #: Errors raised while answering (a bad case step); `_run_case` re-raises the first.
        self.errors: list[Exception] = []
        self._lock = threading.Lock()
        self._release = threading.Event()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_class())
        self._httpd.daemon_threads = True
        port = self._httpd.server_address[1]
        self.origin = f"http://127.0.0.1:{port}"
        # A short poll interval keeps `shutdown()` quick: it waits for the next poll.
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        self._release.set()  # ends every `hang`
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join()

    def _record(self, request: RecordedRequest) -> Mapping[str, Any] | None:
        with self._lock:
            self.requests.append(request)
            index = len(self.requests) - 1
        return self.steps[index] if index < len(self.steps) else None

    def _handler_class(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _handle(self) -> None:
                try:
                    self._handle_step()
                except Exception as exc:
                    server.errors.append(exc)
                    self.close_connection = True

            def _handle_step(self) -> None:
                at = time.perf_counter()
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                headers = {name.lower(): value for name, value in self.headers.items()}
                step = server._record(RecordedRequest(self.command, self.path, headers, body, at))
                if step is None:
                    # More requests than the case has answers: make it visible in the diff.
                    self._answer({"status": 599, "json": {"error": "MOCK_EXHAUSTED"}})
                elif step.get("fault") == "drop":
                    self.close_connection = True
                    with contextlib.suppress(OSError):
                        self.connection.shutdown(socket.SHUT_RDWR)
                elif step.get("fault") == "hang":
                    server._release.wait()
                    self.close_connection = True
                elif "fault" in step:
                    raise ContractError(f"Unknown fault {step['fault']!r}")
                else:
                    self._answer(step)

            def _answer(self, step: Mapping[str, Any]) -> None:
                headers, body = _answer_parts(step, server.origin)
                self.send_response(cast(int, step["status"]))
                for name, value in headers.items():
                    self.send_header(name, value)
                if body is not None:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body is not None:
                    self.wfile.write(body)

            do_GET = _handle
            do_POST = _handle
            do_DELETE = _handle

        return Handler


# ---------------------------------------------------------------------------
# Calling the SDK
# ---------------------------------------------------------------------------


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _object_arg(args: Sequence[Any], index: int) -> dict[str, Any] | None:
    """An input dict, its top-level keys in Python casing (§2); nested values unchanged."""
    if index >= len(args) or args[index] is None:
        return None
    value = args[index]
    if not isinstance(value, dict):
        raise ContractError(f"call.args[{index}] must be an object")
    return {_snake(key): item for key, item in cast(dict[str, Any], value).items()}


def _string_arg(args: Sequence[Any], index: int) -> str:
    value = args[index] if index < len(args) else None
    if not isinstance(value, str):
        raise ContractError(f"call.args[{index}] must be a string")
    return value


def _render_input(args: Sequence[Any]) -> RenderInput:
    value = _object_arg(args, 0)
    if value is None:
        raise ContractError("call.args[0] must be the render input")
    return cast(RenderInput, value)


#: The normalization of a call's value, run once the call's clock has stopped.
_Normalize = Callable[[], Any]


def _invoke_sync(client: PoliPage, method: str, args: Sequence[Any]) -> _Normalize:
    """Calls `call.method` and returns how to normalize its value.

    The normalization (hashing the bytes, reading the descriptor) runs after the call's
    clock has stopped, so `minCallMs` times the SDK call alone.
    """
    if method == "render.pdf":
        data = client.render.pdf(_render_input(args))
        return lambda: _bytes(data)
    if method == "render.pdfStream":
        with client.render.pdf_stream(_render_input(args)) as chunks:
            streamed = b"".join(chunks)
        return lambda: _bytes(streamed)
    if method == "render.document":
        descriptor = client.render.document(_render_input(args))
        return lambda: _descriptor(descriptor)
    if method == "render.preview":
        rendered = client.render.preview(_render_input(args))
        return lambda: _preview(rendered)
    if method == "auth.whoami":
        identity = client.auth.whoami()
        return lambda: _identity(identity)
    if method == "documents.get":
        document = client.documents.get(_string_arg(args, 0))
        return lambda: _descriptor(document)
    if method == "documents.preview":
        preview = client.documents.preview(_string_arg(args, 0))
        return lambda: _preview(preview)
    if method == "documents.thumbnails":
        options = cast(ThumbnailOptions | None, _object_arg(args, 1))
        thumbnails = client.documents.thumbnails(_string_arg(args, 0), options)
        return lambda: _thumbnails(thumbnails)
    if method == "documents.delete":
        client.documents.delete(_string_arg(args, 0))
        return lambda: None  # N-DELETE-NULL
    if method == "documents.proof":
        proof = client.documents.proof(_string_arg(args, 0))
        return lambda: _proof_result(proof)
    if method == "documents.verify":
        verified = client.documents.verify(_string_arg(args, 0))
        return lambda: _verify_result(verified)
    raise ContractError(f"Unknown SDK method in the contract: {method}")


async def _invoke_async(client: AsyncPoliPage, method: str, args: Sequence[Any]) -> _Normalize:
    """The asyncio form of `_invoke_sync`."""
    if method == "render.pdf":
        data = await client.render.pdf(_render_input(args))
        return lambda: _bytes(data)
    if method == "render.pdfStream":
        async with client.render.pdf_stream(_render_input(args)) as chunks:
            streamed = b"".join([chunk async for chunk in chunks])
        return lambda: _bytes(streamed)
    if method == "render.document":
        descriptor = await client.render.document(_render_input(args))
        return lambda: _descriptor(descriptor)
    if method == "render.preview":
        rendered = await client.render.preview(_render_input(args))
        return lambda: _preview(rendered)
    if method == "auth.whoami":
        identity = await client.auth.whoami()
        return lambda: _identity(identity)
    if method == "documents.get":
        document = await client.documents.get(_string_arg(args, 0))
        return lambda: _descriptor(document)
    if method == "documents.preview":
        preview = await client.documents.preview(_string_arg(args, 0))
        return lambda: _preview(preview)
    if method == "documents.thumbnails":
        options = cast(ThumbnailOptions | None, _object_arg(args, 1))
        thumbnails = await client.documents.thumbnails(_string_arg(args, 0), options)
        return lambda: _thumbnails(thumbnails)
    if method == "documents.delete":
        await client.documents.delete(_string_arg(args, 0))
        return lambda: None  # N-DELETE-NULL
    if method == "documents.proof":
        proof = await client.documents.proof(_string_arg(args, 0))
        return lambda: _proof_result(proof)
    if method == "documents.verify":
        verified = await client.documents.verify(_string_arg(args, 0))
        return lambda: _verify_result(verified)
    raise ContractError(f"Unknown SDK method in the contract: {method}")


class _StopCall(BaseException):
    """Raised from `on_retry` at the `stopAfterRetryEvents`-th retry event (control flow).

    The Python SDK has no cancellation, so the test abandons the call this way. The SDK
    swallows an `Exception` raised by a hook; a `BaseException` passes through it.
    """


class _Recorder:
    """The client options and hooks of one case run, and the events they record."""

    def __init__(self, case: Mapping[str, Any], origin: str) -> None:
        #: Absent: the client gets none of the three, so its defaults apply.
        options = cast(Mapping[str, Any] | None, case.get("options"))
        self.api_key: str = case.get("apiKey", TEST_API_KEY)
        self.stop_after: int | None = case.get("stopAfterRetryEvents")
        self.events: list[dict[str, Any]] = []
        self._retries = 0
        self._call_start = 0.0
        #: The call's duration in milliseconds, set by `stop_call`.
        self.call_ms = 0.0
        self.kwargs: dict[str, Any] = {
            "api_key": self.api_key,
            "base_url": origin,
            "on_request": self.on_request,
            "on_retry": self.on_retry,
        }
        if options is not None:
            self.kwargs["max_retries"] = options["maxRetries"]
            self.kwargs["retry_delay"] = options["retryDelayMs"] / 1000
            self.kwargs["timeout"] = options["timeoutMs"] / 1000

    def start_call(self) -> None:
        """Start the call's clock, right before the method is invoked (monotonic)."""
        self._call_start = time.perf_counter()

    def stop_call(self) -> None:
        """Stop it when the call has returned or raised, before anything is compared."""
        self.call_ms = (time.perf_counter() - self._call_start) * 1000.0

    def on_request(self, event: RequestEvent) -> None:
        self.events.append({"type": "request", "attempt": event.attempt})

    def on_retry(self, event: RetryEvent) -> None:
        # N-DURATION-MS: `delay_ms` is a float.
        self.events.append(
            {"type": "retry", "attempt": event.attempt, "delayMs": round(event.delay_ms)}
        )
        self._retries += 1
        if self._retries == self.stop_after:
            raise _StopCall


def _run_sync(case: Mapping[str, Any], recorder: _Recorder) -> dict[str, Any] | None:
    call = cast(Mapping[str, Any], case["call"])
    try:
        with PoliPage(**recorder.kwargs) as client:
            recorder.start_call()
            try:
                normalize = _invoke_sync(client, call["method"], call["args"])
            finally:
                recorder.stop_call()
            value = normalize()
    except _StopCall:
        return None
    except ContractError:
        raise
    except Exception as err:
        return {"ok": False, "error": _normalize_error(err)}
    return {"ok": True, "value": value}


async def _run_async(case: Mapping[str, Any], recorder: _Recorder) -> dict[str, Any] | None:
    call = cast(Mapping[str, Any], case["call"])
    try:
        async with AsyncPoliPage(**recorder.kwargs) as client:
            recorder.start_call()
            try:
                normalize = await _invoke_async(client, call["method"], call["args"])
            finally:
                recorder.stop_call()
            value = normalize()
    except _StopCall:
        return None
    except ContractError:
        raise
    except Exception as err:
        return {"ok": False, "error": _normalize_error(err)}
    return {"ok": True, "value": value}


# ---------------------------------------------------------------------------
# Comparing one case
# ---------------------------------------------------------------------------

_UUID_V4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def _describe_requests(
    recorded: Sequence[RecordedRequest],
    expected: Sequence[Mapping[str, Any]],
    api_key: str,
) -> list[dict[str, Any]]:
    """The recorded requests in the shape of `expect.requests`.

    A field that breaks the expectation keeps the observed value, so the diff shows it.
    """
    first_key: str | None = None
    out: list[dict[str, Any]] = []
    for i, req in enumerate(recorded):
        want = expected[i] if i < len(expected) else {}
        authorization = req.headers.get("authorization")
        if authorization is None:
            auth = "none"
        elif authorization == f"Bearer {api_key}":
            auth = "bearer"
        else:
            auth = f"unexpected Authorization: {authorization}"
        key = req.headers.get("idempotency-key")
        if key is None:
            idempotency_key = "absent"
        elif not _UUID_V4.match(key):
            idempotency_key = f"not a lowercase UUID v4: {key}"
        else:
            first_key = first_key or key
            idempotency_key = "stable" if key == first_key else f"changed: {first_key} then {key}"
        item: dict[str, Any] = {
            "method": req.method,
            "path": req.path,
            "auth": auth,
            "idempotencyKey": idempotency_key,
        }
        if "json" in want:
            try:
                item["json"] = json.loads(req.body)
            except ValueError:
                item["json"] = f"body is not JSON: {req.body!r}"
        if "headers" in want:
            item["headers"] = {
                name: _describe_header(name, req.headers.get(name.lower()), pattern)
                for name, pattern in cast(dict[str, str], want["headers"]).items()
            }
        if "minGapMsBefore" in want:
            # N-DURATION-MS: the measured gap is compared in integer milliseconds, so a
            # timer waking a fraction of a millisecond early is not a short wait.
            gap_ms = round((req.at - recorded[i - 1].at) * 1000) if i > 0 else 0
            min_gap = want["minGapMsBefore"]
            item["minGapMsBefore"] = min_gap if gap_ms >= min_gap else f"only {gap_ms} ms"
        out.append(item)
    return out


def _describe_header(name: str, value: str | None, pattern: str) -> str:
    """`pattern` when the header matches it, else what was sent.

    The contract's `User-Agent` expression accepts any SDK's name: this one's is checked too.
    """
    if value is None or not re.search(pattern, value):
        return f"sent {value!r}"
    if name.lower() == "user-agent" and not value.startswith(f"poli-page-sdk-{SDK_NAME}/"):
        return f"sent {value!r}"
    return pattern


def _describe_events(
    actual: Sequence[Mapping[str, Any]], expected: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The observed events, with a delay inside an expected range shown as that range."""
    out: list[dict[str, Any]] = []
    for i, event in enumerate(actual):
        want = expected[i] if i < len(expected) else {}
        delay = want.get("delayMs")
        if (
            event["type"] == "retry"
            and want.get("type") == "retry"
            and isinstance(delay, dict)
            and cast(dict[str, int], delay)["min"] <= event["delayMs"]
            and event["delayMs"] < cast(dict[str, int], delay)["max"]
        ):
            out.append({**event, "delayMs": delay})
        else:
            out.append(dict(event))
    return out


def _expected_prefix(
    case: Mapping[str, Any],
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]], bool]:
    """(events, requests, check_result), cut at the `stopAfterRetryEvents`-th retry event."""
    expect = cast(Mapping[str, Any], case["expect"])
    events = cast(list[Mapping[str, Any]], expect["events"])
    requests = cast(list[Mapping[str, Any]], expect["requests"])
    stop: int | None = case.get("stopAfterRetryEvents")
    if stop is None:
        return events, requests, True
    retries = 0
    for end, event in enumerate(events):
        if event["type"] == "retry":
            retries += 1
            if retries == stop:
                cut = events[: end + 1]
                attempts = sum(1 for e in cut if e["type"] == "request")
                return cut, requests[:attempts], False
    raise ContractError(f"stopAfterRetryEvents {stop}: the case has fewer retries")


def _run_case(case: Mapping[str, Any], flavor: str) -> None:
    requires = case.get("requires")
    if requires not in KNOWN_REQUIREMENTS:
        raise ContractError(f"Unknown case requirement: {requires!r}")
    if cast(Mapping[str, Any], case["call"]).get("cancelAfterMs") is not None:
        raise ContractError("The Python SDK has no cancellation: cancelAfterMs cannot run")
    _substitute(case, "http://127.0.0.1")  # an unknown placeholder fails before any request
    server = MockServer(cast(list[Mapping[str, Any]], case["responses"]))
    try:
        recorder = _Recorder(case, server.origin)
        if flavor == "sync":
            result = _run_sync(case, recorder)
        else:
            result = asyncio.run(_run_async(case, recorder))
    finally:
        server.close()
    if server.errors:
        raise server.errors[0]

    events, requests, check_result = _expected_prefix(case)
    min_call_ms = cast(Mapping[str, Any], case["expect"]).get("minCallMs")
    if min_call_ms is not None:
        # N-DURATION-MS: compared in integer milliseconds, so a timer waking a fraction of a
        # millisecond early is not a short call.
        took = round(recorder.call_ms)
        assert (min_call_ms if took >= min_call_ms else f"only {took} ms") == min_call_ms, (
            "minCallMs"
        )
    mock = server.origin
    actual_requests = _describe_requests(server.requests, requests, recorder.api_key)
    assert actual_requests == _substitute(requests, mock), "requests"
    assert _describe_events(recorder.events, events) == events, "on_request / on_retry events"
    if check_result:
        expected_result = _substitute(cast(Mapping[str, Any], case["expect"])["result"], mock)
        assert result == expected_result, "result"


# ---------------------------------------------------------------------------
# Census (census/ of the mirror)
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[1]

#: The mirror's scripts: `census.py`, what it needs to read a Python SDK, and the docs check.
_MIRROR_FILES = ("census/census.py", "census/queries/python.scm", "check-consumer.py")


def _download(client: httpx.Client, url: str) -> bytes:
    """The body of `url`. A transport error, a timeout or an error status is tried 7 times."""
    for attempt in range(6):
        try:
            return client.get(url).raise_for_status().content
        except httpx.HTTPError:
            time.sleep(2**attempt)
    return client.get(url).raise_for_status().content


@pytest.fixture(scope="module")
def mirror(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The scripts of the pinned mirror commit, downloaded."""
    commit = (_REPO_ROOT / "api-contract.pin").read_text(encoding="utf-8").split()[0]
    base = f"https://raw.githubusercontent.com/poli-page/api-contract/{commit}"
    directory = tmp_path_factory.mktemp("mirror")
    (directory / "census" / "queries").mkdir(parents=True)
    # No custom transport: it would make httpx ignore `HTTPS_PROXY`.
    with httpx.Client(timeout=30) as client:
        for name in _MIRROR_FILES:
            (directory / name).write_bytes(_download(client, f"{base}/{name}"))
    return directory


@pytest.mark.parametrize(
    ("failures", "raised"),
    [
        ([], None),
        ([429, 503, httpx.ReadTimeout], None),
        ([500] * 7, httpx.HTTPStatusError),
    ],
)
def test_census_download_retries_the_whole_request(
    monkeypatch: pytest.MonkeyPatch,
    failures: list[int | type[httpx.TransportError]],
    raised: type[Exception] | None,
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _: None)
    left = list(failures)

    def answer(request: httpx.Request) -> httpx.Response:
        if not left:
            return httpx.Response(200, content=b"census")
        failure = left.pop(0)
        if isinstance(failure, int):
            return httpx.Response(failure)
        raise failure("too slow", request=request)

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        if raised is None:
            assert _download(client, "https://mirror.test/census.py") == b"census"
        else:
            with pytest.raises(raised):
                _download(client, "https://mirror.test/census.py")
    assert left == []


# ---------------------------------------------------------------------------
# Reference pages (scripts/extract-api/main.py, check-consumer.py docs)
# ---------------------------------------------------------------------------

#: What the extractor and `check-consumer.py docs` read, relative to the repo root.
_DOCS_INPUTS = (
    "src",
    "scripts/extract-api",
    "examples",
    "demo",
    "docs/src/content/docs",
    "surface.map",
    "api-contract.pin",
    "README.md",
    "CHANGELOG.md",
)


def _copy_docs_inputs(root: Path) -> None:
    # Without the generated (gitignored) pages: the extractor run under test writes them.
    ignore = shutil.ignore_patterns("reference", "__pycache__")
    for name in _DOCS_INPUTS:
        source, target = _REPO_ROOT / name, root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=ignore)
        else:
            shutil.copy(source, target)


def _extract(root: Path, contract: str | None) -> subprocess.CompletedProcess[str]:
    """Runs the extractor of the copy at `root`; it downloads the pinned contract without one."""
    env = {key: value for key, value in os.environ.items() if key != "POLI_CONTRACT"}
    if contract:
        env["POLI_CONTRACT"] = contract
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "extract-api" / "main.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _git_history(tmp: Path) -> str:
    """A git directory with the releases, which `check-consumer.py docs` reads.

    The repo's own, unless it is shallow (CI's checkout) or missing: then a clone.
    """
    run = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository", "--absolute-git-dir"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if run.returncode == 0:
        shallow, git_dir = run.stdout.splitlines()
        if shallow == "false":
            return git_dir
    clone = tmp / "history"
    url = "https://github.com/poli-page/sdk-python"
    command = ["git", "clone", "--no-checkout", "--quiet", url, str(clone)]
    for _ in range(3):
        with contextlib.suppress(subprocess.SubprocessError):
            subprocess.run(command, check=True, timeout=120)
            break
        shutil.rmtree(clone, ignore_errors=True)
    else:
        subprocess.run(command, check=True, timeout=120)
    return str(clone / ".git")


def _page_slug(method: str) -> str:
    """The page name `check-consumer.py docs` expects for a contract method."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", method).replace(".", "-").lower()


def _table(page: str, prop: str) -> list[dict[str, Any]]:
    """The rows of the page's `ParamsTable` (`params`) or `ErrorTable` (`errors`) blocks."""
    found = re.findall(rf"^<\w+Table {prop}=\{{(.*)\}} />$", page, re.MULTILINE)
    return [row for rows in found for row in cast(list[dict[str, Any]], json.loads(rows))]


@pytest.mark.parametrize(
    ("failures", "downloads"),
    [
        ([], True),
        ([429, 503, TimeoutError], True),
        ([500] * 7, False),
    ],
)
def test_extractor_retries_the_contract_download(
    monkeypatch: pytest.MonkeyPatch, failures: list[int | type[OSError]], downloads: bool
) -> None:
    path = _REPO_ROOT / "scripts" / "extract-api" / "main.py"
    spec = importlib.util.spec_from_file_location("extract_api", path)
    assert spec is not None and spec.loader is not None
    extractor = importlib.util.module_from_spec(spec)
    # `dataclass` looks its module up here.
    monkeypatch.setitem(sys.modules, spec.name, extractor)
    spec.loader.exec_module(extractor)
    monkeypatch.delenv("POLI_CONTRACT", raising=False)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    left = list(failures)

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        if not left:
            return io.BytesIO(b'{"formatVersion": 4}')
        failure = left.pop(0)
        if isinstance(failure, int):
            raise urllib.error.HTTPError(url, failure, "failed", None, None)  # type: ignore[arg-type]
        raise failure

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    if downloads:
        assert extractor._load_contract() == {"formatVersion": 4}
    else:
        with pytest.raises(SystemExit, match="cannot download"):
            extractor._load_contract()
    assert left == []


# ---------------------------------------------------------------------------
# Suite
# ---------------------------------------------------------------------------

_CONTRACT_PATH = os.environ.get("POLI_CONTRACT")

if not _CONTRACT_PATH:

    def test_poli_contract_is_set() -> None:
        pytest.fail(
            "POLI_CONTRACT is not set: set it to the path of the contract.json of the commit "
            'api-contract.pin names (in CI the "API contract" step provides it)'
        )

else:
    CONTRACT = _load_contract(_CONTRACT_PATH)
    #: Absolute: the census runs from a copy of the sources.
    CENSUS_CONTRACT = str(Path(_CONTRACT_PATH).resolve())
    POLICY = cast(dict[str, Any], CONTRACT["policy"])
    ALL_CASES = cast(list[dict[str, Any]], CONTRACT["cases"])
    SDK_CASES = [c for c in ALL_CASES if c.get("kind") == "sdk"]
    RUNS_CANCELLATION = SDK_NAME in cast(list[str], POLICY["cancellationSdks"])

    def _runs(case: Mapping[str, Any]) -> bool:
        return case.get("requires") != "cancellation" or RUNS_CANCELLATION

    RUNNING_IDS = {c["id"] for c in SDK_CASES if _runs(c)}
    #: (case id, client) of every `test_case` run that passed; the last test reads it.
    PASSED: set[tuple[str, str]] = set()

    def test_contract_has_sdk_cases_and_known_kinds() -> None:
        assert SDK_CASES, 'the contract has no kind "sdk" case'
        unknown = [c.get("kind") for c in ALL_CASES if c.get("kind") not in ("sdk", "impl")]
        assert unknown == [], 'case kinds other than "sdk" and "impl"'

    def test_applies_only_the_normalizations_the_contract_allows() -> None:
        allowed = cast(list[str], POLICY["normalizations"])
        assert [n for n in NORMALIZATIONS_USED if n not in allowed] == []

    def test_sdk_messages_match_policy() -> None:
        errors = cast(dict[str, dict[str, str]], POLICY["sdkErrors"])
        download = errors["DOWNLOAD_FAILED"]
        messages = {
            "invalid_options": MESSAGE_INVALID_OPTIONS,
            "network_error": MESSAGE_NETWORK_ERROR,
            "timeout": MESSAGE_TIMEOUT,
            "DOWNLOAD_FAILED": MESSAGE_DOWNLOAD_FAILED,
            "invalid_response": MESSAGE_INVALID_RESPONSE,
            # `fileHelperOnly`: this SDK has the file helpers (`poli_page.fs`).
            "io_error": MESSAGE_IO_ERROR,
            "PROJECT_REQUIRED_FOR_DOCUMENT": MESSAGE_PROJECT_REQUIRED,
        }
        assert messages == {code: errors[code]["message"] for code in messages}
        assert errors["io_error"]["readMessage"] == MESSAGE_IO_READ_ERROR
        assert download["networkMessage"] == MESSAGE_DOWNLOAD_FAILED_NETWORK
        assert download["timeoutMessage"] == MESSAGE_DOWNLOAD_FAILED_TIMEOUT
        sdk_codes = set(errors) - ({"aborted"} if not RUNS_CANCELLATION else set())
        assert sdk_codes == set(messages), "SDK codes of the policy this SDK raises"

    def test_to_payload_matches_the_integration_policy() -> None:
        # The SDK error each code of `implStatusForSdkCode` is raised as.
        raised_as: dict[str, PoliPageError] = {
            "network_error": APIConnectionError(MESSAGE_NETWORK_ERROR, code="network_error"),
            "timeout": APITimeoutError("Request timed out after 1000ms", code="timeout"),
            "invalid_response": InvalidResponseError(
                "Invalid response: HTTP 200 body is not JSON",
                code="invalid_response",
                status=200,
                request_id="req_1",
            ),
        }
        statuses = cast(dict[str, int], POLICY["implStatusForSdkCode"])
        assert set(raised_as) == set(statuses), "SDK codes with an integration status"
        for code, err in raised_as.items():
            payload = err.to_payload()
            assert list(payload) == cast(list[str], POLICY["implErrorBody"]), code
            assert payload["status"] == statuses[code], code
        # The error's own status is unchanged: an invalid_response keeps its 2xx.
        assert raised_as["invalid_response"].status == 200

    def test_client_defaults_match() -> None:
        assert POLICY["defaults"] == {
            "baseUrl": DEFAULT_BASE_URL,
            "maxRetries": DEFAULT_MAX_RETRIES,
            "retryDelayMs": DEFAULT_RETRY_DELAY_SECONDS * 1000,
            "timeoutMs": DEFAULT_TIMEOUT_SECONDS * 1000,
        }

    def test_retry_policy_matches() -> None:
        assert set(NON_RETRYABLE_CODES) == set(cast(list[str], POLICY["nonRetryableCodes"]))
        assert POLICY["retryAfterClampMs"] == RETRY_AFTER_CAP_SECONDS * 1000

    def _params() -> list[Any]:
        params: list[Any] = []
        for case in SDK_CASES:
            for flavor in FLAVORS:
                marks: list[pytest.MarkDecorator] = []
                if not _runs(case):
                    marks.append(
                        pytest.mark.skip(reason=f"policy.cancellationSdks does not list {SDK_NAME}")
                    )
                params.append(pytest.param(case, flavor, id=f"{case['id']}-{flavor}", marks=marks))
        return params

    @pytest.mark.parametrize(("case", "flavor"), _params())
    def test_case(case: dict[str, Any], flavor: str, monkeypatch: pytest.MonkeyPatch) -> None:
        # The client reads these only for an omitted option, and the recorder passes both:
        # an environment that defines them must not change the outcome.
        monkeypatch.setenv("POLI_PAGE_API_KEY", "pp_sandbox_ffffffffffffffffffffffffffffffff")
        monkeypatch.setenv("POLI_PAGE_BASE_URL", "http://127.0.0.1:9")
        _run_case(case, flavor)
        PASSED.add((case["id"], flavor))

    @pytest.mark.parametrize(
        ("module", "type_name", "problems"),
        [
            pytest.param(None, None, [], id="the SDK as it is"),
            pytest.param(
                "_render.py",
                "RenderSync",
                ["RenderSync: extra method render.fake_method"],
                id="a fake sync method",
            ),
            pytest.param(
                "_documents.py",
                "DocumentsAsync",
                ["DocumentsAsync: extra method documents.fake_method"],
                id="a fake async method",
            ),
            pytest.param(
                "_client.py",
                "PoliPage",
                ["PoliPage: extra client member fake_method"],
                id="a fake client method",
            ),
            pytest.param(
                "_async_client.py",
                "AsyncPoliPage",
                ["AsyncPoliPage: extra client member fake_method"],
                id="a fake async client method",
            ),
        ],
    )
    def test_census(
        mirror: Path,
        tmp_path: Path,
        module: str | None,
        type_name: str | None,
        problems: list[str],
    ) -> None:
        shutil.copytree(_REPO_ROOT / "src", tmp_path / "src")
        shutil.copy(_REPO_ROOT / "surface.map", tmp_path)
        if module:
            path = tmp_path / "src" / "poli_page" / module
            source = path.read_text(encoding="utf-8")
            header = f"class {type_name}:\n"
            assert header in source
            fake = f"{header}    def fake_method(self) -> None: ...\n\n"
            path.write_text(source.replace(header, fake), encoding="utf-8")
        run = subprocess.run(
            [sys.executable, str(mirror / "census" / "census.py")],
            cwd=tmp_path,
            env={**os.environ, "POLI_CONTRACT": CENSUS_CONTRACT},
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.stdout.splitlines() == problems, run.stderr
        assert run.returncode == (1 if problems else 0), run.stderr

    @pytest.fixture(scope="module")
    def reference(tmp_path_factory: pytest.TempPathFactory) -> Path:
        """A copy of the repo's docs inputs, with the reference pages extracted."""
        root = tmp_path_factory.mktemp("reference")
        _copy_docs_inputs(root)
        run = _extract(root, CENSUS_CONTRACT)
        assert run.returncode == 0, run.stderr
        return root

    def test_docs_coverage(mirror: Path, reference: Path, tmp_path: Path) -> None:
        run = subprocess.run(
            [sys.executable, str(mirror / "check-consumer.py"), "docs"],
            cwd=reference,
            env={**os.environ, "POLI_CONTRACT": CENSUS_CONTRACT, "GIT_DIR": _git_history(tmp_path)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.stdout.splitlines() == [], run.stderr
        assert run.returncode == 0, run.stderr

    @pytest.mark.parametrize("method", CONTRACT["sdkMethods"], ids=lambda m: m["method"])
    def test_method_page_follows_the_contract(method: dict[str, Any], reference: Path) -> None:
        pages = reference / "docs" / "src" / "content" / "docs" / "reference" / "methods"
        page = (pages / f"{_page_slug(method['method'])}.mdx").read_text(encoding="utf-8")
        surface = json.loads((_REPO_ROOT / "surface.map").read_text(encoding="utf-8"))
        rows = _table(page, "params")
        # A param is its own row, a field of a `TypedDict` row, or the type `surface.map` maps.
        named = {row["name"].rpartition(".")[2] for row in rows}
        named |= {
            param
            for type_name, param in surface["params"].items()
            if any(type_name in row["type"] for row in rows)
        }
        assert [p["name"] for p in method["params"] if p["name"] not in named] == []
        codes = {
            row["code"]
            for row in CONTRACT["errors"]
            if f"{row['method']} {row['route']}" == method["route"]
        }
        assert codes, method["route"]
        assert sorted(codes - {row["code"] for row in _table(page, "errors")}) == []

    _HTTP = {"network_error", "timeout"}
    _JSON = _HTTP | {"invalid_response"}
    _RENDER = _JSON | {"PROJECT_REQUIRED_FOR_DOCUMENT"}
    _DOWNLOAD = _RENDER | {"DOWNLOAD_FAILED"}

    @pytest.mark.parametrize(
        ("slug", "calls", "sdk_codes"),
        [
            ("render-document", "render.document", _RENDER),
            ("render-preview", "render.preview", _HTTP | {"PROJECT_REQUIRED_FOR_DOCUMENT"}),
            ("render-pdf", "render.pdf", _DOWNLOAD),
            ("render-pdf-stream", "render.pdfStream", _DOWNLOAD),
            ("render-to-file", "render.document", _DOWNLOAD | {"io_error"}),
            ("documents-preview", "documents.preview", _HTTP),
            ("documents-verify-bytes", "documents.verify", _JSON),
            ("documents-verify-file", "documents.verify", _JSON | {"io_error"}),
        ],
    )
    def test_method_page_lists_what_the_sdk_raises(
        slug: str, calls: str, sdk_codes: set[str], reference: Path
    ) -> None:
        pages = reference / "docs" / "src" / "content" / "docs" / "reference" / "methods"
        page = (pages / f"{slug}.mdx").read_text(encoding="utf-8")
        codes = {row["code"] for row in _table(page, "errors")}
        assert codes & set(POLICY["sdkErrors"]) == sdk_codes
        # A helper's page also lists the API codes of the route it calls.
        route = next(m["route"] for m in CONTRACT["sdkMethods"] if m["method"] == calls)
        rows = {r["code"] for r in CONTRACT["errors"] if f"{r['method']} {r['route']}" == route}
        assert rows, route
        assert sorted(rows - codes) == []

    def test_render_pages_list_the_local_code_without_an_api_row(tmp_path: Path) -> None:
        # The SDK raises it itself, whatever the contract's rows say.
        _copy_docs_inputs(tmp_path)
        code = "PROJECT_REQUIRED_FOR_DOCUMENT"
        contract = json.loads(Path(CENSUS_CONTRACT).read_text(encoding="utf-8"))
        contract["errors"] = [row for row in contract["errors"] if row["code"] != code]
        edited = tmp_path / "contract.json"
        edited.write_text(json.dumps(contract), encoding="utf-8")
        run = _extract(tmp_path, str(edited))
        assert run.returncode == 0, run.stderr
        pages = tmp_path / "docs" / "src" / "content" / "docs" / "reference" / "methods"
        slugs = ("render-document", "render-preview", "render-pdf", "render-pdf-stream")
        for slug in (*slugs, "render-to-file"):
            page = (pages / f"{slug}.mdx").read_text(encoding="utf-8")
            assert code in {row["code"] for row in _table(page, "errors")}, slug

    def test_errors_page_lists_the_contract_codes(reference: Path) -> None:
        directory = reference / "docs" / "src" / "content" / "docs" / "reference"
        rows = _table((directory / "errors.mdx").read_text(encoding="utf-8"), "errors")
        sdk_codes = set(POLICY["sdkErrors"]) - (set() if RUNS_CANCELLATION else {"aborted"})
        expected = {*POLICY["apiCodes"], *CONTRACT["reservedCodes"], *sdk_codes}
        assert sorted(row["code"] for row in rows) == sorted(expected)
        assert [row["code"] for row in rows if not row["when"]] == []
        meta = json.loads((directory / "_meta.json").read_text(encoding="utf-8"))
        assert sorted(entry["code"] for entry in meta["errors"]) == sorted(expected)

    def _extra_code(contract: dict[str, Any]) -> None:
        contract["policy"]["apiCodes"]["FAKE_CODE"] = 400

    def _extra_param(contract: dict[str, Any]) -> None:
        method = next(m for m in contract["sdkMethods"] if m["method"] == "render.pdf")
        method["params"].append({"name": "watermark", "required": False, "type": "string"})

    def _extra_method(contract: dict[str, Any]) -> None:
        method = {"method": "documents.archive", "params": [], "route": "POST /v1/archive"}
        contract["sdkMethods"].append(method)

    @pytest.mark.parametrize(
        ("edit", "missing"),
        [
            pytest.param(_extra_code, "FAKE_CODE", id="a code without a description"),
            pytest.param(_extra_param, "watermark", id="a param the SDK lacks"),
            pytest.param(_extra_method, "documents.archive", id="a method the SDK lacks"),
        ],
    )
    def test_extractor_fails_on_what_the_sdk_lacks(
        edit: Callable[[dict[str, Any]], None], missing: str, tmp_path: Path
    ) -> None:
        _copy_docs_inputs(tmp_path)
        contract = json.loads(Path(CENSUS_CONTRACT).read_text(encoding="utf-8"))
        edit(contract)
        edited = tmp_path / "contract.json"
        edited.write_text(json.dumps(contract), encoding="utf-8")
        run = _extract(tmp_path, str(edited))
        assert run.returncode == 1, run.stderr
        assert missing in run.stderr

    @pytest.mark.parametrize(
        ("file", "old", "new", "message"),
        [
            pytest.param(
                "examples/documents_preview.py",
                None,
                None,
                "no example calls documents.preview",
                id="a method without an example",
            ),
            pytest.param(
                "src/poli_page/fs.py",
                "_open_part",
                "_open_target",
                "no method calls _open_part",
                id="a renamed function that raises a code",
            ),
            pytest.param(
                "src/poli_page/_documents.py",
                "return self.verify(_sha256_hex_of_file(path))",
                "verify = self.verify\n        return verify(_sha256_hex_of_file(path))",
                "no route found for documents.verify_file",
                id="a helper whose call is not followed",
            ),
        ],
    )
    def test_extractor_fails_on_a_source_it_cannot_follow(
        file: str, old: str | None, new: str | None, message: str, tmp_path: Path
    ) -> None:
        _copy_docs_inputs(tmp_path)
        path = tmp_path / file
        if old is None or new is None:
            path.unlink()
        else:
            source = path.read_text(encoding="utf-8")
            assert old in source
            path.write_text(source.replace(old, new), encoding="utf-8")
        run = _extract(tmp_path, CENSUS_CONTRACT)
        assert run.returncode == 1, run.stderr
        assert message in run.stderr

    def test_extractor_downloads_the_pinned_contract(tmp_path: Path) -> None:
        # The docs workflow sets no POLI_CONTRACT.
        _copy_docs_inputs(tmp_path)
        run = _extract(tmp_path, None)
        assert run.returncode == 0, run.stderr

    # Keep this test after `test_case`: pytest runs a module's tests in file order.
    def test_every_case_passed() -> None:
        expected = {(case_id, flavor) for case_id in RUNNING_IDS for flavor in FLAVORS}
        assert sorted(PASSED ^ expected) == [], "cases that did not pass, on either client"
