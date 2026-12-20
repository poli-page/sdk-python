"""Port of sdk-node/tests/error.test.ts, adapted to the Python error hierarchy.

The Node SDK ships a single `PoliPageError` and tests the predicates by
constructing it with varied `(code, status)` pairs. The Python SDK ships a
class hierarchy (plan §7), so the predicates are tested by instantiating each
subclass directly.
"""

from __future__ import annotations

import pytest

from poli_page import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    ConflictError,
    GoneError,
    InternalServerError,
    InvalidResponseError,
    NotFoundError,
    PermissionDeniedError,
    PoliPageError,
    RateLimitError,
    UnprocessableEntityError,
    error_codes,
)
from poli_page._errors import classify


class TestConstruction:
    def test_preserves_message_code_status_request_id(self) -> None:
        err = InternalServerError("boom", code="INTERNAL_ERROR", status=500, request_id="req_abc")
        assert err.message == "boom"
        assert str(err) == "boom"
        assert err.code == "INTERNAL_ERROR"
        assert err.status == 500
        assert err.request_id == "req_abc"
        assert err.response is None

    def test_is_exception_subclass(self) -> None:
        err = BadRequestError("bad", code="VALIDATION_ERROR", status=400)
        assert isinstance(err, Exception)
        assert isinstance(err, PoliPageError)
        assert isinstance(err, APIStatusError)

    def test_connection_error_has_no_status(self) -> None:
        err = APIConnectionError("net down", code="network_error")
        assert err.status is None
        assert err.request_id is None
        assert isinstance(err, PoliPageError)

    def test_timeout_is_connection_error_subclass(self) -> None:
        err = APITimeoutError("slow", code="timeout")
        assert isinstance(err, APIConnectionError)
        assert err.status is None


class TestIsAuthError:
    def test_true_for_401(self) -> None:
        assert AuthenticationError("m", code="INVALID_API_KEY", status=401).is_auth_error()

    def test_true_for_expired_key_401(self) -> None:
        assert AuthenticationError("m", code="API_KEY_EXPIRED", status=401).is_auth_error()

    def test_true_for_project_out_of_scope_403(self) -> None:
        err = PermissionDeniedError("m", code="PROJECT_OUT_OF_SCOPE", status=403)
        assert err.is_auth_error()

    @pytest.mark.parametrize("code", ["PROJECT_ROLE_REQUIRED", "PROJECT_ACCESS_REQUIRES_PRO"])
    def test_true_for_project_access_403(self, code: str) -> None:
        assert PermissionDeniedError("m", code=code, status=403).is_auth_error()

    def test_true_for_403(self) -> None:
        assert PermissionDeniedError("m", code="FORBIDDEN", status=403).is_auth_error()

    def test_false_for_404(self) -> None:
        assert NotFoundError("m", code="NOT_FOUND", status=404).is_auth_error() is False

    def test_false_for_network_error(self) -> None:
        assert APIConnectionError("m", code="network_error").is_auth_error() is False


class TestPredicatesReadStatusAndCode:
    """SDK spec §8.1: the helpers read `status` and `code`, whatever the subclass."""

    def test_download_failed_with_storage_403_is_an_auth_error(self) -> None:
        err = PoliPageError("Failed to download PDF: HTTP 403", code="DOWNLOAD_FAILED", status=403)
        assert err.is_auth_error() is True
        assert err.is_network_error() is False

    def test_download_failed_network_error_is_not_a_network_error(self) -> None:
        err = PoliPageError("Failed to download PDF: network error", code="DOWNLOAD_FAILED")
        assert err.is_network_error() is False
        assert err.is_retryable() is False

    def test_unmapped_status_reads_status(self) -> None:
        err = APIStatusError("m", code="X", status=400)
        assert err.is_validation_error() is True


class TestIsRateLimitError:
    def test_true_for_429(self) -> None:
        assert RateLimitError("m", code="QUOTA_EXCEEDED", status=429).is_rate_limit_error()

    def test_false_for_500(self) -> None:
        err = InternalServerError("m", code="INTERNAL_ERROR", status=500)
        assert err.is_rate_limit_error() is False


class TestIsValidationError:
    def test_true_for_400(self) -> None:
        assert BadRequestError("m", code="VALIDATION_ERROR", status=400).is_validation_error()

    def test_false_for_401(self) -> None:
        err = AuthenticationError("m", code="INVALID_API_KEY", status=401)
        assert err.is_validation_error() is False


class TestIsNetworkError:
    def test_true_for_network_error_code(self) -> None:
        assert APIConnectionError("m", code="network_error").is_network_error()

    def test_true_for_timeout(self) -> None:
        assert APITimeoutError("m", code="timeout").is_network_error()

    def test_false_for_internal_server_error(self) -> None:
        err = InternalServerError("m", code="INTERNAL_ERROR", status=500)
        assert err.is_network_error() is False


class TestIsRetryable:
    def test_true_for_5xx(self) -> None:
        assert InternalServerError("m", code="INTERNAL_ERROR", status=500).is_retryable()
        assert InternalServerError("m", code="INTERNAL_ERROR", status=502).is_retryable()

    def test_true_for_429(self) -> None:
        assert RateLimitError("m", code="RATE_LIMIT_EXCEEDED", status=429).is_retryable()

    @pytest.mark.parametrize(
        ("status", "code"),
        [
            (429, "QUOTA_EXCEEDED"),
            (429, "OVERAGE_CAP_EXCEEDED"),
            (502, "STORAGE_ACCESS_DENIED"),
        ],
    )
    def test_false_for_the_never_retried_codes(self, status: int, code: str) -> None:
        # SDK spec §9.1: waiting cannot fix them.
        assert classify(status=status, code=code, message="m", request_id=None).is_retryable() is (
            False
        )

    def test_false_for_a_download_failure_with_a_storage_status(self) -> None:
        err = PoliPageError("Failed to download PDF: HTTP 403", code="DOWNLOAD_FAILED", status=403)
        assert err.is_retryable() is False

    @pytest.mark.parametrize("status", [503, 429])
    def test_download_failed_is_never_retryable_whatever_the_storage_status(
        self, status: int
    ) -> None:
        err = PoliPageError(
            f"Failed to download PDF: HTTP {status}", code="DOWNLOAD_FAILED", status=status
        )
        assert err.is_retryable() is False

    def test_a_503_api_code_is_still_retryable(self) -> None:
        err = classify(status=503, code="PUBLISH_IN_PROGRESS", message="m", request_id=None)
        assert err.is_retryable() is True

    def test_true_for_network_and_timeout(self) -> None:
        assert APIConnectionError("m", code="network_error").is_retryable()
        assert APITimeoutError("m", code="timeout").is_retryable()

    def test_false_for_validation_error(self) -> None:
        err = BadRequestError("m", code="VALIDATION_ERROR", status=400)
        assert err.is_retryable() is False

    def test_false_for_invalid_response(self) -> None:
        err = InvalidResponseError(
            "Invalid response: HTTP 200 body is not JSON", code="invalid_response", status=200
        )
        assert err.is_retryable() is False

    @pytest.mark.parametrize("status", [None, 500, 503, 429])
    def test_invalid_response_and_io_error_are_never_retryable(self, status: int | None) -> None:
        # Whatever the status: the codes alone decide.
        assert PoliPageError("m", code="invalid_response", status=status).is_retryable() is False
        assert PoliPageError("m", code="io_error", status=status).is_retryable() is False

    def test_false_for_io_error(self) -> None:
        err = PoliPageError("Failed to write PDF: disk full", code="io_error")
        assert err.is_retryable() is False
        assert err.is_network_error() is False

    def test_false_for_aborted_base_error(self) -> None:
        # `aborted` doesn't have its own subclass: it's a bare PoliPageError
        # raised from the async cancellation handler. Per spec, never retryable.
        err = PoliPageError("cancelled", code="aborted")
        assert err.is_retryable() is False


class TestToPayload:
    def test_api_status_error_uses_api_status(self) -> None:
        err = AuthenticationError(
            "Forbidden", code="authentication_failed", status=401, request_id="req_abc"
        )
        assert err.to_payload() == {
            "code": "authentication_failed",
            "message": "Forbidden",
            "status": 401,
            "requestId": "req_abc",
        }

    def test_connection_error_uses_503(self) -> None:
        err = APIConnectionError("net down", code="network_error")
        assert err.to_payload()["status"] == 503
        assert err.status is None

    def test_timeout_uses_504(self) -> None:
        err = APITimeoutError("slow", code="timeout")
        assert err.to_payload()["status"] == 504
        assert err.status is None

    def test_invalid_response_uses_502_and_keeps_its_own_status(self) -> None:
        err = InvalidResponseError(
            "Invalid response: HTTP 200 body is not JSON",
            code="invalid_response",
            status=200,
            request_id="req_1",
        )
        assert err.to_payload() == {
            "code": "invalid_response",
            "message": "Invalid response: HTTP 200 body is not JSON",
            "status": 502,
            "requestId": "req_1",
        }
        assert err.status == 200

    def test_io_error_has_no_status(self) -> None:
        err = PoliPageError("Failed to write PDF: disk full", code="io_error")
        assert err.to_payload()["status"] is None

    @pytest.mark.parametrize(
        "err",
        [
            AuthenticationError("m", code="INVALID_API_KEY", status=401, request_id="r"),
            APIConnectionError("m", code="network_error"),
            APITimeoutError("m", code="timeout"),
            InvalidResponseError("m", code="invalid_response", status=200),
            PoliPageError("m", code="io_error"),
            PoliPageError("m", code="DOWNLOAD_FAILED", status=403),
        ],
    )
    def test_has_exactly_the_four_keys(self, err: PoliPageError) -> None:
        assert list(err.to_payload()) == ["code", "message", "status", "requestId"]

    def test_request_id_uses_camelcase_wire_key(self) -> None:
        # D2 / Plan 0 — payload keys are wire format (camelCase).
        err = APIConnectionError("net down", code="network_error")
        payload = err.to_payload()
        assert "requestId" in payload
        assert "request_id" not in payload
        assert payload["requestId"] is None

    def test_bare_base_error_passes_through_attributes(self) -> None:
        err = PoliPageError("cancelled", code="aborted")
        assert err.to_payload() == {
            "code": "aborted",
            "message": "cancelled",
            "status": None,
            "requestId": None,
        }


class TestClassify:
    @pytest.mark.parametrize(
        ("status", "expected_cls"),
        [
            (400, BadRequestError),
            (401, AuthenticationError),
            (403, PermissionDeniedError),
            (404, NotFoundError),
            (409, ConflictError),
            (410, GoneError),
            (422, UnprocessableEntityError),
            (429, RateLimitError),
            (500, InternalServerError),
            (502, InternalServerError),
            (503, InternalServerError),
            (504, InternalServerError),
        ],
    )
    def test_returns_correct_subclass_for_status(
        self, status: int, expected_cls: type[PoliPageError]
    ) -> None:
        err = classify(status=status, code="SOMETHING", message="msg", request_id=None)
        assert isinstance(err, expected_cls)
        assert err.status == status
        assert err.code == "SOMETHING"
        assert err.message == "msg"

    @pytest.mark.parametrize(
        ("status", "code", "expected_cls"),
        [
            (401, "API_KEY_EXPIRED", AuthenticationError),
            (403, "PROJECT_OUT_OF_SCOPE", PermissionDeniedError),
            (403, "PROJECT_ROLE_REQUIRED", PermissionDeniedError),
            (403, "PROJECT_ACCESS_REQUIRES_PRO", PermissionDeniedError),
        ],
    )
    def test_api_keys_codes_keep_their_category_and_are_not_retried(
        self, status: int, code: str, expected_cls: type[APIStatusError]
    ) -> None:
        err = classify(status=status, code=code, message="msg", request_id="r")
        assert type(err) is expected_cls
        assert err.status == status
        assert err.code == code
        assert err.is_auth_error()
        assert err.is_retryable() is False

    def test_falls_back_to_api_status_error_for_unmapped_4xx(self) -> None:
        # 418 isn't in the explicit map; should still classify as a status error.
        err = classify(status=418, code="IM_A_TEAPOT", message="msg", request_id="r")
        assert isinstance(err, APIStatusError)
        assert err.status == 418
        assert err.request_id == "r"


class TestErrorCodes:
    # The 48 API codes of the contract, each exposed as a constant
    # whose value is its own name.
    API_CODES: frozenset[str] = frozenset(
        {
            # Kept.
            "MISSING_API_KEY",
            "INVALID_API_KEY",
            "ORGANIZATION_CANCELLED",
            "ORGANIZATION_PURGED",
            "FORBIDDEN",
            "VALIDATION_ERROR",
            "MISSING_DATA",
            "MISSING_TEMPLATE_SLUG",
            "PROJECT_REQUIRED_FOR_DOCUMENT",
            "NOT_FOUND",
            "DOCUMENT_NOT_FOUND",
            "QUOTA_EXCEEDED",
            "OVERAGE_CAP_EXCEEDED",
            "INTERNAL_ERROR",
            # Added with environments.
            "PUBLISH_IN_PROGRESS",
            "ENVIRONMENT_MISMATCH",
            "PROJECT_NOT_IN_ENVIRONMENT",
            "TEMPLATE_NOT_FOUND",
            "DOCUMENT_GONE",
            "ENVIRONMENT_PROTECTED",
            "ORGANIZATION_PAYMENT_GRACE",
            "EMPTY_DOCUMENT",
            "STORAGE_ACCESS_DENIED",
            "ORGANIZATION_MIGRATING",
            "PROJECT_NOT_FOUND",
            "TEMPLATE_ERROR",
            "TEMPLATE_UNSAFE",
            "THUMBNAILS_NOT_AVAILABLE",
            "RATE_LIMIT_EXCEEDED",
            "RENDER_BODY_TOO_LARGE",
            "DOCUMENT_TOO_LARGE",
            "RENDER_TIMEOUT",
            # Added with the API keys redesign (API v0.17.0).
            "API_KEY_EXPIRED",
            "PROJECT_OUT_OF_SCOPE",
            # Added with project-level access (API v0.18.0).
            "PROJECT_ROLE_REQUIRED",
            "PROJECT_ACCESS_REQUIRES_PRO",
            # Added with the document integrity proof (API v0.19.0).
            "PROOF_NOT_AVAILABLE",
            "PROOF_SIGNING_UNAVAILABLE",
            # Added with the project upload and publish (API v0.24.0).
            "PROJECT_TOO_LARGE",
            "UPLOAD_NOT_FOUND",
            "UPLOAD_CHECKSUM_MISMATCH",
            "UPLOAD_FILE_MISSING",
            # Added with `auth.whoami` (API v0.25.0).
            "SESSION_EXPIRED",
            "MFA_ENROLMENT_REQUIRED",
            "NOT_A_MEMBER",
            "MISSING_ORG_CONTEXT",
            "ACCOUNT_DELETION_SCHEDULED",
            "CLIENT_VERSION_UNSUPPORTED",
        }
    )

    def test_known_api_codes_exposed(self) -> None:
        assert len(self.API_CODES) == 48
        for code in self.API_CODES:
            assert getattr(error_codes, code) == code

    def test_known_api_codes_are_exactly_the_contract_codes(self) -> None:
        exposed = {
            name
            for name, value in vars(error_codes).items()
            if name.isupper() and isinstance(value, str) and value == name
        }
        assert exposed - {"DOWNLOAD_FAILED"} == self.API_CODES

    @pytest.mark.parametrize(
        "removed",
        [
            "VERSION_NOT_FOUND",
            "INVALID_VERSION_FORMAT",
            "VERSION_REQUIRED",
            "INVALID_VERSION_FOR_KEY_ENV",
            "MISSING_PROJECT_OR_TEMPLATE",
            "GONE",
            "PAYMENT_REQUIRED",
        ],
    )
    def test_removed_codes_not_exposed(self, removed: str) -> None:
        assert not hasattr(error_codes, removed)

    def test_reserved_sdk_codes_exposed(self) -> None:
        # plan §7.2 — SDK-internal codes also live as constants.
        assert error_codes.INVALID_OPTIONS == "invalid_options"
        assert error_codes.NETWORK_ERROR == "network_error"
        assert error_codes.TIMEOUT == "timeout"
        assert error_codes.ABORTED == "aborted"
        assert error_codes.UNKNOWN_ERROR == "unknown_error"
        assert error_codes.DOWNLOAD_FAILED == "DOWNLOAD_FAILED"
        assert error_codes.INVALID_RESPONSE == "invalid_response"
        assert error_codes.IO_ERROR == "io_error"

    def test_storage_required_not_exposed(self) -> None:
        # plan §7.4 — STORAGE_REQUIRED was retired; do NOT ship as a constant.
        assert not hasattr(error_codes, "STORAGE_REQUIRED")
