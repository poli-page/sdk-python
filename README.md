# Poli Page SDK for Python

[![Pypi](https://img.shields.io/pypi/v/poli-page?style=flat&logo=python&logoColor=ffffff&label=Pypi&cacheSeconds=3600)](https://pypi.org/project/poli-page/)
[![Downloads](https://img.shields.io/pypi/dm/poli-page?style=flat&logo=python&logoColor=ffffff&label=Downloads&cacheSeconds=3600)](https://pypi.org/project/poli-page/)
[![Ci](https://img.shields.io/github/actions/workflow/status/poli-page/sdk-python/ci.yml?branch=main&style=flat&logo=githubactions&logoColor=ffffff&label=Ci)](https://github.com/poli-page/sdk-python/actions/workflows/ci.yml)
[![Codeql](https://img.shields.io/github/actions/workflow/status/poli-page/sdk-python/codeql.yml?branch=main&style=flat&logo=github&logoColor=ffffff&label=Codeql)](https://github.com/poli-page/sdk-python/actions/workflows/codeql.yml)
[![Coverage](https://img.shields.io/codecov/c/github/poli-page/sdk-python?style=flat&logo=codecov&logoColor=ffffff&label=Coverage)](https://codecov.io/gh/poli-page/sdk-python)
[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13-blue?style=flat&logo=python&logoColor=ffffff)](https://github.com/poli-page/sdk-python)
[![Types](https://img.shields.io/badge/Types-py.typed-blue?style=flat&logo=python&logoColor=ffffff)](https://peps.python.org/pep-0561/)
[![Linter](https://img.shields.io/badge/Linter-Ruff-blue?style=flat&logo=python&logoColor=ffffff)](https://github.com/astral-sh/ruff)
[![Deps](https://img.shields.io/badge/Deps-up%20to%20date-brightgreen?style=flat&logo=python&logoColor=ffffff)](https://github.com/poli-page/sdk-python/network/dependencies)
[![Docs](https://img.shields.io/badge/Docs-online-brightgreen?style=flat&logo=readthedocs&logoColor=ffffff)](https://poli-page.github.io/sdk-python/)
[![License](https://img.shields.io/github/license/poli-page/sdk-python?style=flat&logo=gnu&logoColor=ffffff&label=License)](LICENSE)

Official Python SDK for [Poli Page](https://poli.page) — render polished PDFs from HTML templates via the Poli Page API.

→ API reference (auto-generated from source): **https://poli-page.github.io/sdk-python/**

## Install

```bash
pip install poli-page
```

Requires Python 3.11 or later.

### Install from a commit

`main` carries the next version, so an integration can follow it before the release is on PyPI:

```bash
pip install "poli-page @ git+https://github.com/poli-page/sdk-python@<commit>"
uv add git+https://github.com/poli-page/sdk-python --rev <commit>
```

`uv add` keeps the requirement `poli-page` and records the commit under `[tool.uv.sources]`, so only your checkout uses it, not the package you publish.

## Quick start

### Render a template by slug

Set `POLI_PAGE_API_KEY` to a `sandbox` key of a fresh organization (`pp_sandbox_…`, see [Authentication & environments](#authentication--environments)), then:

<!-- example: examples/docs/quick_start.py -->
```python
from poli_page import PoliPage

client = PoliPage()  # reads POLI_PAGE_API_KEY from the environment

pdf = client.render.pdf(
    {
        "project": "getting-started",
        "template": "welcome",
        "data": {"name": "SDK Demo"},
    }
)
# pdf is bytes
```

Every organization gets a `getting-started` project, published into its `sandbox` environment when the organization is created, with a `welcome` template. A sandbox key renders it with no setup, so the snippet above runs as-is on a fresh organization. It is a normal, editable project: in an organization that renamed it, deleted it or removed it from `sandbox`, the API answers `404 PROJECT_NOT_FOUND` or `404 PROJECT_NOT_IN_ENVIRONMENT`, so use a fresh organization to follow along.

There is no version to pick: a render uses the project's copy published in the API key's environment. For your own templates, publish the project to the environment of the key you render with, then swap the slugs:

<!-- example: examples/render_pdf.py -->
```python
# Demonstrates: client.render.pdf(input) — render a stored project template to PDF bytes.
from poli_page import PoliPage

client = PoliPage()  # picks up POLI_PAGE_API_KEY from the environment

pdf = client.render.pdf(
    {
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001", "total": 1280},
    }
)

# `pdf` is a `bytes` object containing the PDF.
print(f"Rendered {len(pdf)} bytes")
```

To preview a template or render inline HTML while you design it, use the playground: <https://play.poli.page>. The API and this SDK render published templates only.

### Async client

Every method is mirrored on `AsyncPoliPage` for asyncio code — same constructor, same options, same return shapes:

<!-- example: examples/docs/async_client.py -->
```python
import asyncio

from poli_page import AsyncPoliPage


async def main():
    async with AsyncPoliPage() as client:  # reads POLI_PAGE_API_KEY
        pdf = await client.render.pdf(
            {
                "project": "getting-started",
                "template": "welcome",
                "data": {"name": "SDK Demo"},
            }
        )


asyncio.run(main())
```

Pick the variant at construction time. The SDK does not auto-detect "am I in an async context" — that pattern bites later.

### Write a PDF to disk

<!-- example: examples/docs/quick_start_to_file.py -->
```python
from poli_page import PoliPage
from poli_page.fs import render_to_file

client = PoliPage()  # reads POLI_PAGE_API_KEY
render_to_file(
    client,
    {
        "project": "getting-started",
        "template": "welcome",
        "data": {"name": "SDK Demo"},
    },
    "./welcome.pdf",
)
```

`render_to_file` streams response bytes directly to disk (bounded memory). Creates parent directories and replaces an existing file, through a temporary file renamed over the target once the PDF is complete: when the render, the download or the write fails, the target is left as it was. A symlink stays a link to the replaced file, and the file keeps its permission mode (not its owner or hard links). A file that cannot be written raises `PoliPageError` with the code `io_error` and the message `Failed to write PDF: <target>: <reason>`, the `OSError` as its `__cause__`. The async variant is `poli_page.fs.async_render_to_file`.

### Try it locally — runnable demos

The repo ships two end-to-end demos that exercise every public method against the real API:

```bash
python demo/sync_demo.py     # synchronous client
python demo/async_demo.py    # asynchronous client
```

The demos render `getting-started`/`welcome`. First run prompts for a `sandbox` key (`pp_sandbox_…`) and saves it to `.env` at the repo root. Subsequent runs are silent. The `POLI_PAGE_API_KEY` env var wins over the file when set; `POLI_PAGE_BASE_URL` (optional) overrides the API host. Outputs land in `demo/output-sync/` and `demo/output-async/`.

Each demo walks nine steps: `render.pdf` → `render.pdf_stream` → `render_to_file` (async: `async_render_to_file`) → `render.document` → `documents.get` → `documents.thumbnails` → `documents.preview` → `documents.delete` → `not-found` (a render of a template that does not exist, caught as `NotFoundError` with code `TEMPLATE_NOT_FOUND`). See [`demo/README.md`](demo/README.md).

### Stream — for large PDFs or piping to S3 / HTTP responses

<!-- example: examples/render_pdf_stream.py -->
```python
# Demonstrates: client.render.pdf_stream(input) — stream a rendered PDF in chunks.
from poli_page import PoliPage

client = PoliPage()

# `pdf_stream` returns a context manager yielding chunks of bytes.
with client.render.pdf_stream(
    {
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001", "total": 1280},
    }
) as chunks:
    with open("invoice.pdf", "wb") as fh:
        for chunk in chunks:
            # Write to a file, an upload or an HTTP response: memory stays bounded.
            fh.write(chunk)
```

The context manager closes the underlying HTTP response deterministically. The async client returns an `async with` / `async for`-able equivalent.

## Working with stored documents

Every render produces a stored document, accessible via `document_id` for later download or thumbnails. `render.pdf` and `render.pdf_stream` are conveniences that chain a presigned-URL fetch internally to return bytes; `render.document` returns just the descriptor (skip the auto-download when you'll fetch the bytes later).

<!-- example: examples/docs/stored_documents.py -->
```python
from poli_page import PoliPage

client = PoliPage()

# 1. Render and store
doc = client.render.document(
    {
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001"},
        "metadata": {"customer_id": "cust_123"},  # your own audit data
    }
)
# doc.document_id, doc.page_count, doc.size_bytes, doc.presigned_pdf_url, doc.metadata, ...

# 2. Save doc.document_id in your database
document_id = doc.document_id

# 3. Later, fetch a fresh presigned URL + download
fresh = client.documents.get(document_id)
pdf = fresh.download_pdf()

# 4. Generate thumbnails
thumbs = client.documents.thumbnails(document_id, {"short_side": 320, "format": "png"})

# 5. When done, soft-delete
client.documents.delete(document_id)
```

The presigned URL has a 15-minute TTL. If `download_pdf()` fails with `code='DOWNLOAD_FAILED'` (HTTP 403 from S3), call `documents.get(id)` to refresh and retry. `DOWNLOAD_FAILED` is never retryable, whatever the storage status: the SDK does not retry it and `is_retryable()` is `False`.

The download is bounded by the client's `timeout` (or the render call's `timeout`): `render.pdf` and `download_pdf()` bound the whole download, and `render.pdf_stream` uses it as an idle timeout, the first byte at most `timeout` after the download starts and then each gap between two chunks, so a large PDF read at your pace is not cut off. Past it, the error is `DOWNLOAD_FAILED` with the message `Failed to download PDF: timeout`. The sync client waits for the download on a worker thread, because httpx's sync transport cannot be interrupted: after a timeout, that download can keep one pooled connection busy until its current httpx read or connect phase ends.

### Document integrity

Every stored document records the SHA-256 of its PDF (`doc.sha256`, `None` on an API that does not send it yet). Two methods turn that into a proof:

<!-- example: examples/docs/document_integrity.py -->
```python
from poli_page import PoliPage

client = PoliPage()

# What Poli Page recorded when it generated the document (also for a deleted or expired one)
result = client.documents.proof("doc_abc123")
print(result.proof.hashes.pdf_sha256)  # SHA-256 of the PDF
print(result.proof.document.state)  # "available", "deleted" or "expired" today
print(result.jws)  # the same proof, signed by Poli Page (ES256, compact JWS)

# Is this PDF one of ours? Hashed on your machine; the file is never uploaded.
verified = client.documents.verify_file("invoice.pdf")  # or verify_bytes(pdf) / verify(sha256)
for match in verified.matches:  # newest first, empty when none
    print(match.document_id, match.state)
```

`proof` returns the signed `jws` as is: the SDK does not verify it. To check the signature offline, fetch `https://api.poli.page/.well-known/jwks.json` and use a JOSE library. `proof.type`, `proof.version` and `state` come back as the API sends them, so a value added later does not break your code.

`verify_file` reads regular files only, in chunks, so a large PDF never sits whole in memory; a missing or unreadable file, a directory or a pipe raises `PoliPageError` with `code='io_error'` and the message `Failed to read file: <path>: <reason>`, and no request is sent. `verify` sends the hash as given: a value that is not 64 lowercase hex characters gets the API's `400 VALIDATION_ERROR`.

## Authentication & environments

An API key belongs to exactly one environment of your organization, and its text names that environment: a key is `pp_{env}_{32 lowercase hex}`, matching

```text
^pp_(?=[a-z][a-z0-9-]{0,19}_)[a-z][a-z0-9]*(?:-[a-z0-9]+)*_[0-9a-f]{32}$
```

The API resolves the environment from the key and renders the project's copy published there; the SDK never sends an environment.

| Environment                           | Key            | Watermark | Counted |
| ------------------------------------- | -------------- | --------- | ------- |
| `sandbox` (every org)                 | `pp_sandbox_…` | yes       | no      |
| `live` (every org, deletable on Pro+) | `pp_live_…`    | no        | yes     |
| created on Pro+ (e.g. `staging`)      | `pp_staging_…` | no        | yes     |

"Counted" means the render counts toward the organization's monthly PDF quota. `sandbox` renders are watermarked, are not counted, and their documents expire at most 7 days after creation. There is no watermark option: a template that wants a watermark outside `sandbox` uses the `poli-watermark` class.

Standard and service keys share this one format. Every key hits the same endpoint, `https://api.poli.page` by default or whatever you pass as `base_url` (see [Configuration](#configuration)). The SDK passes the key through as a `Bearer` token and does not check its format.

### Environment variables

Configure without hard-coding:

| Variable | Purpose |
| -------- | ------- |
| `POLI_PAGE_API_KEY` | Used when `api_key=` is omitted (or `None`) on the constructor; an explicit `api_key=""` raises `invalid_options` |
| `POLI_PAGE_BASE_URL` | Used when `base_url=` is omitted (default `https://api.poli.page`) |

## Methods

| Method | Returns | Description |
| ------ | ------- | ----------- |
| `client.render.pdf(input)` | `bytes` | Render a PDF, return bytes |
| `client.render.pdf_stream(input)` | context manager yielding `bytes` chunks | Render and stream the response |
| `client.render.document(input)` | `DocumentDescriptor` | Render and return descriptor (skip auto-download) |
| `client.render.preview(input)` | `DocumentPreviewResult` | Render paginated HTML and its page count, nothing stored |
| `client.documents.get(id)` | `DocumentDescriptor` | Retrieve a stored document |
| `client.documents.preview(id)` | `DocumentPreviewResult` | Stored document's paginated HTML |
| `client.documents.thumbnails(id, options=None)` | `list[Thumbnail]` | Page thumbnails (JPEG/PNG/WebP, base64) |
| `client.documents.delete(id)` | `None` | Soft-delete a stored document (idempotent) |
| `client.documents.proof(id)` | `DocumentProofResult` | The proof of a document's generation, and its JWS |
| `client.documents.verify(sha256)` | `VerifyResult` | The stored documents whose PDF has this SHA-256 |
| `client.documents.verify_bytes(data)` | `VerifyResult` | Hash bytes locally, then `verify` |
| `client.documents.verify_file(path)` | `VerifyResult` | Hash a file locally (read in chunks), then `verify` |
| `client.auth.whoami()` | `Identity` | The identity of the API key: its `auth`, `key` and `org` |
| `render_to_file(client, input, path)` *(from `poli_page.fs`)* | `None` | Render and stream to disk |

Every method above also exists on `AsyncPoliPage` (with `async def` / `await`); helpers are `poli_page.fs.async_render_to_file` and `AsyncDocumentDescriptor.download_pdf` (async). The async `verify_bytes` and `verify_file` hash in a worker thread, so the event loop stays free.

## Configuration

| Option | Type | Default | Description |
| ------ | ---- | ------- | ----------- |
| `api_key` | str | (`POLI_PAGE_API_KEY` env var) | API key of one environment (`pp_{env}_…`) |
| `base_url` | str | `https://api.poli.page` | API base URL |
| `max_retries` | int | 2 | Max retry attempts on retryable errors |
| `retry_delay` | float (seconds) | 0.5 | Base delay before the first retry |
| `timeout` | float (seconds) | 60.0 | Per-request timeout; also bounds the PDF download |
| `on_retry` | callable | — | Called before each retry sleep with a `RetryEvent` |
| `on_error` | callable | — | Called when a call terminates in error with a `PoliPageError` |
| `http_client` | `httpx.Client` (or `AsyncClient`) | — | Inject a pre-configured httpx client (proxies, custom TLS, shared pool) |

> **Unit note**: `retry_delay` and `timeout` are **seconds** (Python idiom). The Node SDK uses milliseconds; if you're porting from that, divide by 1000.

### Branching with `with_options`

When you need different settings for a single call (a longer timeout for a heavy render, fewer retries on a webhook-driven path), branch the client instead of reconstructing it:

<!-- example: examples/docs/with_options.py -->
```python
from poli_page import PoliPage

client = PoliPage()

slow_client = client.with_options(timeout=120.0, max_retries=5)
pdf = slow_client.render.pdf(
    {"project": "billing", "template": "yearly-report", "data": {"year": 2026}}
)
```

`with_options` returns a **new** client; unspecified options inherit from the original. The branch owns its own connection pool, so closing one does not close the other. The async client exposes the same method on `AsyncPoliPage`.

## Error handling

The SDK ships a typed error hierarchy. Catch the broad base (`PoliPageError`) or the specific subclass — both work:

<!-- example: examples/docs/error_handling.py -->
```python
from poli_page import AuthenticationError, PoliPage, PoliPageError, RateLimitError

client = PoliPage()

try:
    client.render.pdf(
        {"project": "billing", "template": "invoice", "data": {"invoiceNumber": "INV-001"}}
    )
except RateLimitError:
    print("Rate limited: queue the job for later.")
except AuthenticationError:
    print("Key refused: refresh your credentials.")
except PoliPageError as err:
    if err.is_retryable():
        print("The SDK already retried up to max_retries.")
    print(err.code, err.status, err.request_id)
```

The hierarchy:

```text
PoliPageError                       # base — catches everything
├── APIConnectionError              # transport-level (no status)
│   └── APITimeoutError             # per-request deadline exceeded
├── InvalidResponseError            # a 2xx whose body is not JSON
└── APIStatusError                  # any non-2xx (carries status)
    ├── BadRequestError             (400)
    ├── AuthenticationError         (401)
    ├── PermissionDeniedError       (403)
    ├── NotFoundError               (404)
    ├── ConflictError               (409)
    ├── GoneError                   (410)
    ├── UnprocessableEntityError    (422)
    ├── RateLimitError              (429)
    └── InternalServerError         (5xx)
```

Predicate helpers are kept for cross-language parity:

- `err.is_auth_error()` — `status` 401 or 403
- `err.is_rate_limit_error()` — `status` 429
- `err.is_validation_error()` — `status` 400
- `err.is_network_error()` — `code` `network_error` or `timeout` (every `APIConnectionError`)
- `err.is_retryable()` — 5xx, 429, network, or timeout, except `QUOTA_EXCEEDED`, `OVERAGE_CAP_EXCEEDED`, `STORAGE_ACCESS_DENIED`, `DOWNLOAD_FAILED`, `invalid_response` and `io_error`

A 2xx answer whose body is not JSON (a proxy or a captive portal answering instead of the API) raises `InvalidResponseError`, a direct `PoliPageError` subclass: code `invalid_response`, the message `Invalid response: HTTP <status> body is not JSON`, the real 2xx as `status`. It is not retried. `err.to_payload()` returns exactly `code`, `message`, `status` and `requestId`, with `status` 502 for it (503 for `network_error`, 504 for `timeout`).

A template the API refuses as unsafe raises `BadRequestError` (400) with code `TEMPLATE_UNSAFE`: the template, a partial or an SVG asset holds script or another injection attempt, and the error's message (the API's `detail`) names the first construct found. It is not retried: fix the template.

A document that uses something the renderer does not support raises `UnprocessableEntityError` (422) with code `UNSUPPORTED_FEATURE`, and the error's message (the API's `detail`) names it. It is not retried.

Authentication failures carry a code you can act on: `INVALID_API_KEY` (401) means the key is malformed, revoked, or belongs to a deleted environment or a disabled or deleted service account. `API_KEY_EXPIRED` (401) means the key's expiry has passed: create a new key in the dashboard and update `POLI_PAGE_API_KEY`. `PROJECT_OUT_OF_SCOPE` (403) means the key is restricted to other projects than the one rendered: use a key that includes the project (a document outside a restricted key's projects answers `404 DOCUMENT_NOT_FOUND`). `PROJECT_ROLE_REQUIRED` (403) means your role on this restricted project is too low (the body names `requiredRole`): ask a maintainer of the project, or an owner or admin, for it. `PROJECT_ACCESS_REQUIRES_PRO` (403) means project-level access needs the Pro plan or above. None of them is retried.

For lifecycle and billing failures, route the user to actionable messages:

<!-- example: examples/docs/lifecycle_errors.py -->
```python
from poli_page import PoliPage, PoliPageError, error_codes

client = PoliPage()


def render_invoice() -> str:
    try:
        client.render.document(
            {"project": "billing", "template": "invoice", "data": {"invoiceNumber": "INV-001"}}
        )
    except PoliPageError as err:
        if err.code == error_codes.ORGANIZATION_PAYMENT_GRACE:
            return "Subscription has unpaid invoices."
        if err.code == error_codes.ORGANIZATION_CANCELLED:
            return "Subscription cancelled: the service is read-only."
        if err.code == error_codes.ORGANIZATION_PURGED:
            return "Organization has been purged."
        if err.code == error_codes.DOCUMENT_NOT_FOUND:
            return "404: no such document."
        if err.code == error_codes.DOCUMENT_GONE:
            return "410: deleted, or an expired sandbox document."
        raise
    return "Invoice rendered."


print(render_invoice())
```

→ Full error reference: https://poli-page.github.io/sdk-python/reference/errors/

## Cancellation

Per-call timeout (overrides the client-level `timeout`):

<!-- example: examples/docs/cancel_timeout.py -->
```python
from poli_page import PoliPage

client = PoliPage()

pdf = client.render.pdf({"project": "billing", "template": "invoice", "data": {}, "timeout": 5.0})
```

For full cancellation in async code, use standard `asyncio` task cancellation:

<!-- example: examples/docs/cancel_task.py -->
```python
import asyncio

from poli_page import AsyncPoliPage


async def main():
    async with AsyncPoliPage() as client:
        task = asyncio.create_task(
            client.render.pdf({"project": "billing", "template": "invoice", "data": {}})
        )
        await asyncio.sleep(0)  # let the render start
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:  # not a PoliPageError, never retried
            print("Render cancelled.")


asyncio.run(main())
```

In sync code, run the call in a thread + cancel via timeout if you need true cancellation; the SDK's per-call `timeout` is the idiomatic path for everything else.

## Observability

Two complementary mechanisms:

### Logger (always-on, silent by default)

<!-- example: examples/docs/logger.py -->
```python
import logging

logging.basicConfig()  # a handler, so the records are printed
# Retries (when an `on_retry` hook is set) at INFO, terminal failures at ERROR:
logging.getLogger("poli_page").setLevel(logging.INFO)
```

One INFO line per retry (only when an `on_retry` hook is set), one ERROR line per terminal failure, and a DEBUG record when a hook raises. A successful request logs nothing. The SDK puts no header and no API key in them.

### Hooks (`on_retry`, `on_error`)

Optional, sync callables; never break the request:

<!-- example: examples/docs/hooks.py -->
```python
import logging

from poli_page import PoliPage, PoliPageError, RetryEvent

log = logging.getLogger(__name__)


def on_retry(event: RetryEvent) -> None:
    log.warning(f"retry {event.attempt} after {event.delay_ms:.0f} ms: {event.reason.code}")


def on_error(err: PoliPageError) -> None:
    log.error(f"Poli Page call failed: {err.code}")


client = PoliPage(on_retry=on_retry, on_error=on_error)  # reads POLI_PAGE_API_KEY
```

For per-HTTP-request hooks, pass your own `httpx.Client` with `event_hooks={...}` to the SDK — that's the httpx-idiomatic path for request/response wiretaps:

<!-- example: examples/docs/http_client_hooks.py -->
```python
import logging
import os

import httpx

from poli_page import PoliPage

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

client = PoliPage(
    api_key=os.environ["POLI_PAGE_API_KEY"],
    http_client=httpx.Client(
        event_hooks={
            "request": [lambda req: log.info("%s %s", req.method, req.url.path)],
            "response": [lambda res: log.info("HTTP %s", res.status_code)],
        }
    ),
)
pdf = client.render.pdf({"project": "billing", "template": "invoice", "data": {}})
```

## Retries & idempotency

The SDK retries on **5xx**, **429**, **network errors**, and **timeouts**, except `QUOTA_EXCEEDED`, `OVERAGE_CAP_EXCEEDED` (429) and `STORAGE_ACCESS_DENIED` (502), which waiting cannot fix: those are raised at once. Before retry `n` (1-based) the SDK waits `retry_delay * 2^(n-1) * j`, with `j` a random factor in `[0.5, 1.5)`; a `Retry-After` header (integer seconds or HTTP-date, clamped to 30 s) replaces it when the server sends one. `Retry-After-Ms` is ignored. Every POST sends an auto-generated `Idempotency-Key` (UUID v4); pass `idempotency_key` in the input dict to override.

## Type system

`py.typed` ships in the wheel. Strict-mode-clean against pyright; mypy strict on `src/` is green in CI as well.

`RenderInput` is the one render input `TypedDict`: `project`, `template` and `data`, plus the optional `format`, `orientation`, `locale`, `metadata`, `idempotency_key` and `timeout`. The request body carries only the documented fields: a key outside that set (such as the removed `version`) is not sent, and a `None` field is left out. Input without a `project` raises `PoliPageError(code="PROJECT_REQUIRED_FOR_DOCUMENT")` before any request.

## Concurrency & thread-safety

The sync client is thread-safe — share a single instance across threads. The async client (`AsyncPoliPage`) is safe to share across asyncio tasks. The client carries no per-request mutable state, so a single instance per process is the expected pattern.

## Runtime support

| Runtime | Status |
| ------- | ------ |
| CPython 3.11 / 3.12 / 3.13 | Supported |
| PyPy 3.11+ | Untested — should work; httpx is the only runtime dep |
| Browsers | Not supported (API keys are server-side secrets) |

**Browsers are not supported.** API keys (`pp_{env}_…`, whatever the environment) are secrets and must never be shipped to a browser. Call the SDK from your backend and proxy the result to the client.

## Requirements

- Python 3.11 or later
- `httpx >= 0.25, < 1.0` (the only runtime dependency)

## Documentation & support

- Platform docs: [docs.poli.page](https://docs.poli.page)
- SDK API reference: [poli-page.github.io/sdk-python](https://poli-page.github.io/sdk-python/)
- Sign up & generate API keys: [app.poli.page](https://app.poli.page)
- Issues: [github.com/poli-page/sdk-python/issues](https://github.com/poli-page/sdk-python/issues)

## License

[MIT](LICENSE) © Poli Page
