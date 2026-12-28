"""Known error codes round-tripped through `PoliPageError.code`.

The Poli Page API may return codes not in this module — the SDK passes whatever
the wire delivers. The constants here exist so callers can write
`if err.code == error_codes.QUOTA_EXCEEDED:` instead of stringly-typed checks.

Spec §7.2 / plan §7.4. Reserved SDK-internal codes (§7.2) sit alongside the
API-supplied codes. The census of the API contract (`surface.map`) reads every
upper-case constant here: the module holds exactly the codes of the pinned
contract that this SDK can meet. When an error answer names no code, `err.code`
is `"unknown_error"`, which is not a contract code and has no constant here.

The docstring under each constant is the text of the reference docs (`scripts/extract-api`),
whose build fails on a code without one.
"""

# Reserved SDK-internal codes (plan §7.2).
INVALID_OPTIONS = "invalid_options"
"""Constructor arguments are missing or malformed (`apiKey is required`)."""
NETWORK_ERROR = "network_error"
"""TCP/TLS-level failure reaching the API (`Network request failed`; the httpx exception is the
`__cause__`). Retryable.
"""
TIMEOUT = "timeout"
"""The request did not complete within `timeout` (`Request timed out after <ms>ms`). Retryable."""
DOWNLOAD_FAILED = "DOWNLOAD_FAILED"
"""The S3 second-hop download failed: `Failed to download PDF: HTTP <status>` with the storage
`status`, or `Failed to download PDF: network error` or `timeout` without one. Never retryable,
whatever the storage status.
"""
INVALID_RESPONSE = "invalid_response"
"""The API answered 2xx with a body that is not JSON. Never retried."""
IO_ERROR = "io_error"
"""A file cannot be written (`render_to_file`: `Failed to write PDF: <path>: <reason>`) or read
(`documents.verify_file`: `Failed to read file: <path>: <reason>`, also for a path that is not a
regular file; no request is sent). The `OSError`, when there is one, is the `__cause__`. Never
retryable.
"""

# Auth.
MISSING_API_KEY = "MISSING_API_KEY"
"""No API key in the request."""
INVALID_API_KEY = "INVALID_API_KEY"
"""The API key is malformed, revoked, or belongs to a deleted environment or a disabled or deleted
service account.
"""
API_KEY_EXPIRED = "API_KEY_EXPIRED"
"""The key's expiry has passed. Not retried."""
ACCOUNT_DELETION_SCHEDULED = "ACCOUNT_DELETION_SCHEDULED"
"""The account is scheduled for deletion (401)."""
ORGANIZATION_DELETION_SCHEDULED = "ORGANIZATION_DELETION_SCHEDULED"
"""The organization is scheduled for deletion (401)."""

# Organization lifecycle / billing.
FORBIDDEN = "FORBIDDEN"
"""The document belongs to another organization or another environment than the key's."""
PROJECT_OUT_OF_SCOPE = "PROJECT_OUT_OF_SCOPE"
"""The key is restricted to other projects than the one rendered (403)."""
PROJECT_ROLE_REQUIRED = "PROJECT_ROLE_REQUIRED"
"""Your role on this restricted project is too low (403). The body names `requiredRole`."""
PROJECT_ACCESS_REQUIRES_PRO = "PROJECT_ACCESS_REQUIRES_PRO"
"""Project-level access needs the Pro plan or above (403)."""
ORGANIZATION_CANCELLED = "ORGANIZATION_CANCELLED"
"""The organization has been cancelled: read-only until purge."""
ORGANIZATION_PURGED = "ORGANIZATION_PURGED"
"""The organization has been purged (410)."""
ORGANIZATION_PAYMENT_GRACE = "ORGANIZATION_PAYMENT_GRACE"
"""The organization has unpaid invoices: it is read-only and writes are refused."""
ORGANIZATION_MIGRATING = "ORGANIZATION_MIGRATING"
"""The organization's storage is being migrated (503). Retryable."""
THUMBNAILS_NOT_AVAILABLE = "THUMBNAILS_NOT_AVAILABLE"
"""Thumbnails are not available on the organization's tier (Free)."""

# Environments.
ENVIRONMENT_MISMATCH = "ENVIRONMENT_MISMATCH"
"""A caller named another environment than the key's. This SDK never sends one."""
ENVIRONMENT_NOT_FOUND = "ENVIRONMENT_NOT_FOUND"
"""The environment was not found (404)."""
ENVIRONMENT_PROTECTED = "ENVIRONMENT_PROTECTED"
"""The environment is protected and the key's role is not owner or admin."""
PROJECT_NOT_IN_ENVIRONMENT = "PROJECT_NOT_IN_ENVIRONMENT"
"""The project was never published in the key's environment, or was removed from it."""
PUBLISH_IN_PROGRESS = "PUBLISH_IN_PROGRESS"
"""The project is being published into this environment (503 with `Retry-After`). Retryable."""

# Not found / gone.
NOT_FOUND = "NOT_FOUND"
"""Generic not found, for example a removed route."""
PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"
"""No project with this slug in the organization."""
TEMPLATE_NOT_FOUND = "TEMPLATE_NOT_FOUND"
"""The template is not in the project's copy published in the key's environment."""
DOCUMENT_NOT_FOUND = "DOCUMENT_NOT_FOUND"
"""No stored document matches the supplied id."""
DOCUMENT_GONE = "DOCUMENT_GONE"
"""The document was deleted, or is a `sandbox` document older than 30 days (410)."""
PROOF_NOT_AVAILABLE = "PROOF_NOT_AVAILABLE"
"""The document has no recorded hash (404). Not retried."""

# Validation.
VALIDATION_ERROR = "VALIDATION_ERROR"
"""The request failed validation, for example thumbnail options out of bounds or a hash that is not
64 lowercase hex characters.
"""
MISSING_DATA = "MISSING_DATA"
"""The request body lacks the required `data` field."""
MISSING_TEMPLATE_SLUG = "MISSING_TEMPLATE_SLUG"
"""The template slug is missing."""
PROJECT_REQUIRED_FOR_DOCUMENT = "PROJECT_REQUIRED_FOR_DOCUMENT"
"""Input without a `project` on a render method. Rejected locally before any HTTP call."""
TEMPLATE_ERROR = "TEMPLATE_ERROR"
"""The engine rejected the template or its data."""
TEMPLATE_UNSAFE = "TEMPLATE_UNSAFE"
"""The template, a partial or an SVG asset holds an injection attempt (400); `detail` names it. Not
retried: fix the template.
"""
UNSUPPORTED_FEATURE = "UNSUPPORTED_FEATURE"
"""The document uses something the renderer does not support (422); the error's message (the API's
`detail`) names it. Not retried.
"""
EMPTY_DOCUMENT = "EMPTY_DOCUMENT"
"""The render produced zero pages."""
RENDER_BODY_TOO_LARGE = "RENDER_BODY_TOO_LARGE"
"""The request body is over the API's size limit (413)."""
DOCUMENT_TOO_LARGE = "DOCUMENT_TOO_LARGE"
"""The document exceeds an engine cap (413)."""

# Rate / quota.
RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
"""Per-key render rate limit reached. Retryable."""
QUOTA_EXCEEDED = "QUOTA_EXCEEDED"
"""Monthly quota reached (429). Not retried: it lasts until the monthly reset."""
OVERAGE_CAP_EXCEEDED = "OVERAGE_CAP_EXCEEDED"
"""Overage cap reached on a paid tier (429). Not retried: it lasts until the monthly reset."""

# Server.
INTERNAL_ERROR = "INTERNAL_ERROR"
"""Unexpected server error, or an error answer whose body is not JSON (message `HTTP <status>`, real
status kept). Retryable.
"""
RENDER_TIMEOUT = "RENDER_TIMEOUT"
"""The engine's time budget expired (504). Retryable."""
STORAGE_ACCESS_DENIED = "STORAGE_ACCESS_DENIED"
"""The organization's own storage bucket refuses access (502). Not retried: restore the bucket role,
then call again.
"""
STORAGE_ERROR = "STORAGE_ERROR"
"""A storage error on the server (500). Retryable."""
TEMPLATE_HTML_MISSING = "TEMPLATE_HTML_MISSING"
"""The template's HTML is missing on the server (500). Retryable."""
PROOF_SIGNING_UNAVAILABLE = "PROOF_SIGNING_UNAVAILABLE"
"""The proof cannot be signed right now (503). Retryable."""
