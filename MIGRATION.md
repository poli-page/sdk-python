# Migration Guide

This file documents breaking changes between versions of `poli-page`
(Python). The package follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html):
while it is on 0.x, a breaking change bumps the minor version, and every
breaking change comes with an entry here.

## From 0.19.0 to 0.29.0

The SDK shares its major.minor with the Poli Page API, so this release follows
0.19.0.

### `error_codes.ABORTED` and `error_codes.UNKNOWN_ERROR` are removed

`error_codes` now holds the codes of the API contract only. The SDK never raised
`aborted` (it has no cancellation). `err.code` is still `"unknown_error"` when an
error answer names no code: compare with the string.

```python
# 0.19.0
if err.code == error_codes.UNKNOWN_ERROR:
    ...

# 0.29.0
if err.code == "unknown_error":
    ...
```

## From 0.11.0 to 0.13.0

The SDK now shares its major.minor with the Poli Page API, so there is no
0.12. This release follows the API contract v0.13.0.

### A 2xx whose body is not JSON is `invalid_response`

It was a raw `json.JSONDecodeError`, which `except PoliPageError` did not
catch. It is now an `InvalidResponseError` (a `PoliPageError`), code
`invalid_response`, message `Invalid response: HTTP <status> body is not JSON`,
with the real 2xx as `status`, the request id, and the `JSONDecodeError` as
`__cause__`. It is not retried. In an integration, `to_payload()` answers 502
for it.

```python
# 0.11.0
except ValueError:  # json.JSONDecodeError: a proxy answered instead of the API
    ...

# 0.13.0
except InvalidResponseError as err:  # from poli_page import InvalidResponseError
    ...  # a proxy answered instead of the API; err.status is its 2xx
```

### `render_to_file()` raises `io_error`

A file that cannot be written raised the `OSError` itself; it is now a
`PoliPageError` with the code `io_error`, the message
`Failed to write PDF: <target>: <reason>` and the `OSError` as `__cause__`. The same holds
for `async_render_to_file()`.

```python
# 0.11.0
except OSError:
    ...

# 0.13.0
except PoliPageError as err:
    if err.code == error_codes.IO_ERROR:
        ...  # disk full, permissions, a missing mount; err.__cause__ is the OSError
```

The PDF now goes to a temporary file next to the target, renamed over it once
complete, so a failure leaves the target as it was. A symlinked target is
resolved first, so the PDF replaces the file the link points to and the link
stays a link. A replaced file keeps its permission mode, but it is a new file:
it is owned by the user running the SDK, and other hard links to the old file
keep the old content. A read-only target is still refused with `io_error`,
before any render, and so is one that is not a regular file (a directory, a
FIFO, a device): `Failed to write PDF: <target>: not a regular file`.

### The PDF download is bounded by `timeout`

The presigned-URL download now uses the client's `timeout` (60 s by default),
or the render call's own `timeout`. `render.pdf()` and `download_pdf()` bound
the whole download, so raise `timeout` if your PDFs take longer than that to
download. `render.pdf_stream()` uses it as an idle timeout: the first byte is
due at most `timeout` after the download starts, then each gap between two
chunks gets `timeout`, and the stream is never cut off for its total length. Past the timeout the error is `DOWNLOAD_FAILED` with the message
`Failed to download PDF: timeout` (was `Failed to download PDF: network error`).

### `render.pdf_stream()` raises `DOWNLOAD_FAILED` from the iterator

A download that fails while you iterate the chunks raises the
`PoliPageError` (`DOWNLOAD_FAILED`) in your loop. It used to raise the httpx
exception there, converted only when the `with` block exited.

```python
# 0.13.0
with client.render.pdf_stream(input) as chunks:
    try:
        for chunk in chunks:
            upload.write(chunk)
    except PoliPageError:  # was httpx.HTTPError here
        upload.abort()
        raise
```

## From 0.10.0 to 0.11.0

The SDK now follows the retry policy and the error messages of the Poli Page
API contract.

### Three codes are no longer retried

`QUOTA_EXCEEDED` and `OVERAGE_CAP_EXCEEDED` (429) and `STORAGE_ACCESS_DENIED`
(502) are raised at once, and `is_retryable()` returns `False` for them. A queue
that requeues on `is_retryable()` now drops these errors: handle them by code
instead, for example hold quota errors until the monthly reset and alert on
`STORAGE_ACCESS_DENIED` until the bucket role is restored. `is_rate_limit_error()`
is still `True` for the two 429s, and `except RateLimitError` still catches them.

```python
# 0.10.0
except PoliPageError as err:
    if err.is_retryable():  # was True for QUOTA_EXCEEDED
        requeue(job)

# 0.11.0
except PoliPageError as err:
    if err.code in (error_codes.QUOTA_EXCEEDED, error_codes.OVERAGE_CAP_EXCEEDED):
        hold_until_monthly_reset(job)
    elif err.is_retryable():
        requeue(job)
```

### An empty `api_key` raises

`PoliPage(api_key="")` raises `invalid_options` even when `POLI_PAGE_API_KEY`
is set. Pass `api_key=None` (or omit it) to read the environment variable.

```python
# 0.10.0: an empty value silently fell back to POLI_PAGE_API_KEY
client = PoliPage(api_key=os.environ.get("MY_KEY", ""))

# 0.11.0
client = PoliPage(api_key=os.environ.get("MY_KEY"))  # None -> POLI_PAGE_API_KEY
```

### `DOWNLOAD_FAILED` predicates follow the storage status

The predicates now read `status` and `code` (SDK spec §8.1) instead of the
exception class. API errors behave as before, apart from the three codes above.
A `DOWNLOAD_FAILED`, raised when the presigned-URL download fails, now carries
the storage's verdict: `is_rate_limit_error()` is `True` for a 429,
`is_validation_error()` for a 400 and `is_auth_error()` for a 401 or 403.
`is_retryable()` stays `False` for every `DOWNLOAD_FAILED`, whatever the storage
status: the SDK does not retry the download and a queue should not requeue it
blindly. To refresh the URL, test the code first:

```python
except PoliPageError as err:
    if err.code == error_codes.DOWNLOAD_FAILED:
        refetch_later(document_id)  # documents.get(id) gives a fresh URL
    elif err.is_retryable():
        requeue(job)
```

### `Retry-After-Ms` is ignored

Only `Retry-After` (integer seconds or an HTTP-date, clamped to 30 s) sets the
delay before a retry.

### Messages

If you match error messages, match `err.code` instead: the SDK-side messages
are now the specification's exact texts (`apiKey is required`,
`Network request failed`, `Request timed out after <ms>ms`,
`Failed to download PDF: HTTP <status>`, `Failed to download PDF: network error`,
`HTTP <status>` for a non-JSON error body, `project is required`). The httpx
exception behind a network, timeout or download failure is the error's
`__cause__`.

## From 0.9.x to 0.10.0

0.10.0 moves the SDK to the environments contract. Nobody depended on the old
contract yet, so every removal ships at once, with no deprecation window.

### API keys name their environment

A key is `pp_{env}_{32 lowercase hex}`, where `{env}` is the one environment
the key belongs to: `pp_sandbox_…`, `pp_live_…`, `pp_staging_…`. It matches

```text
^pp_(?=[a-z][a-z0-9-]{0,19}_)[a-z][a-z0-9]*(?:-[a-z0-9]+)*_[0-9a-f]{32}$
```

The `pp_test_` and `pp_sa_` prefixes are gone; standard and service keys share
this one format. Replace a `pp_test_…` key with a key of your organization's
`sandbox` environment, and a `pp_sa_…` key with a key of the environment it
should render in. The SDK passes the key through unchanged and does not check
its format. `DocumentDescriptor.environment` is now any environment name the
API returns (`Environment = str`).

### No more `version`

A render uses the project's copy published in the key's environment. Publish
the project to that environment instead of pinning a version.

```python
# 0.9.x
client.render.pdf({"project": "billing", "template": "invoice", "version": "1.0.0", "data": data})

# 0.10.0
client.render.pdf({"project": "billing", "template": "invoice", "data": data})
```

The SDK no longer sends a `version` key left in the input dict; remove it all
the same. `DocumentDescriptor.version` / `AsyncDocumentDescriptor.version` are
gone.

### No more `render.preview` or inline HTML

`render.preview` (sync and async) and inline-HTML rendering are removed. To
preview a template or render inline HTML while you design it, use the
playground at https://play.poli.page. `documents.preview(id)`, the stored HTML
of a document you already rendered, stays.

```python
# 0.9.x
result = client.render.preview({"template": "<h1>Hello {{ name }}</h1>", "data": data})

# 0.10.0: publish the template, render it, then read its stored HTML
doc = client.render.document({"project": "billing", "template": "invoice", "data": data})
stored = client.documents.preview(doc.document_id)
```

### Types

| 0.9.x | 0.10.0 |
|---|---|
| `ProjectModeInput` | `RenderInput` (the only render input type) |
| `InlineModeInput` | removed |
| `RenderInput` (union of both) | `RenderInput` (the `TypedDict` above) |
| `PreviewResult` | removed |
| `Environment = Literal["sandbox", "live"]` | `Environment = str` |
| `ThumbnailOptions.width` required | every `ThumbnailOptions` key optional |

### Error codes

| 0.9.x constant | 0.10.0 |
|---|---|
| `GONE` | `DOCUMENT_GONE` (`410`: deleted, or a `sandbox` document older than 30 days) |
| `PAYMENT_REQUIRED` | `ORGANIZATION_PAYMENT_GRACE` (`403`) |
| `VERSION_NOT_FOUND`, `INVALID_VERSION_FORMAT`, `VERSION_REQUIRED`, `INVALID_VERSION_FOR_KEY_ENV` | removed with versions |
| `MISSING_PROJECT_OR_TEMPLATE` | removed |

New constants: `PUBLISH_IN_PROGRESS`, `ENVIRONMENT_MISMATCH`,
`PROJECT_NOT_IN_ENVIRONMENT`, `TEMPLATE_NOT_FOUND`, `DOCUMENT_GONE`,
`ENVIRONMENT_PROTECTED`, `ORGANIZATION_PAYMENT_GRACE`, `EMPTY_DOCUMENT`,
`STORAGE_ACCESS_DENIED`, `ORGANIZATION_MIGRATING`, `PROJECT_NOT_FOUND`,
`TEMPLATE_ERROR`, `THUMBNAILS_NOT_AVAILABLE`, `RATE_LIMIT_EXCEEDED`,
`RENDER_BODY_TOO_LARGE`, `DOCUMENT_TOO_LARGE` and `RENDER_TIMEOUT`. A code the
SDK does not list still reaches `err.code` verbatim.

```python
# 0.9.x
if err.code == error_codes.GONE:
    ...
if err.code == error_codes.PAYMENT_REQUIRED:
    ...

# 0.10.0
if err.code == error_codes.DOCUMENT_GONE:
    ...
if err.code == error_codes.ORGANIZATION_PAYMENT_GRACE:
    ...
```

### Thumbnails and delete

- `documents.thumbnails(id, options=None)`: every option is optional, `format`
  also accepts `"webp"`, and with no option the API defaults apply (400 px
  `jpeg`).
- `documents.delete(id)` is idempotent: deleting an already-deleted document
  succeeds (`204`).

See [CHANGELOG.md](CHANGELOG.md#0100---2026-10-27) for the full list.

## 0.9.0

The first public release. There are no prior public releases to migrate from.

### Coming from `@poli-page/sdk` (Node)?

The Python and Node SDKs share a single contract (`sdk-specification.md`).
Behavior — retry policy, error codes, predicates, project-mode constraint —
is identical. The differences are surface-level, not semantic:

| Concern | Node | Python |
|---|---|---|
| Casing | camelCase | snake_case |
| Class | `new PoliPage({ apiKey })` | `PoliPage(api_key=...)` |
| Async | `await client.render.pdf(...)` | `await AsyncPoliPage(...).render.pdf(...)` (separate class) |
| Errors | single `PoliPageError` + predicates | typed hierarchy + same predicates |
| File helper | `import { renderToFile } from '@poli-page/sdk/node'` | `from poli_page.fs import render_to_file` |
| Stream | returns a `ReadableStream` | returns a context manager yielding bytes |
| Time units | milliseconds (`retryDelay: 500`, `timeout: 60_000`) | seconds (`retry_delay=0.5`, `timeout=60.0`) |
| Cancellation | `AbortSignal` | per-call `timeout=`; `asyncio.CancelledError` in async |
| Idempotency override | `idempotencyKey: "..."` in input | `idempotency_key: "..."` in input |

`metadata` on `DocumentDescriptor` is **always** present (defaults to `{}`)
on both SDKs — parity with Node's `RawDocumentDescriptor.metadata: RenderMetadata`.

### Storage workflow (0.9.0)

Every `render.*` (except `render.preview`) produces a stored document
server-side. `render.pdf` and `render.pdf_stream` are SDK conveniences that
chain a presigned-URL fetch internally to return PDF bytes. `render.document`
returns just the descriptor — use it when you'd rather hold the `document_id`
and fetch bytes later.

This means `render.pdf` makes two HTTP calls (`POST /v1/render` +
`GET presigned_pdf_url`). The presigned URL is short-lived (15 min) —
refresh via `client.documents.get(id)` when needed.

`render.preview` is the exception — it doesn't store and returns paginated
HTML directly. It's also the only render method that accepts inline-mode HTML.

See [CHANGELOG.md](CHANGELOG.md) for the full per-feature list.
