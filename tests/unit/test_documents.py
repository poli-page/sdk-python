"""Unit tests for `client.documents.*` (port of sdk-node/tests/documents.test.ts).

Each method is exercised end-to-end through the PoliPage client (mocked via
respx). URL-encoding, body wrap/unwrap, and header parsing are the
points where the wire format and SDK shape diverge — these tests pin them.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import respx

from poli_page import (
    BadRequestError,
    DocumentDescriptor,
    DocumentPreviewResult,
    DocumentProofResult,
    GoneError,
    IntegrityMatch,
    NotFoundError,
    PoliPage,
    PoliPageError,
    Thumbnail,
    VerifyResult,
)

TEST_BASE_URL = "https://test.example"
PRESIGNED_URL = "https://presigned.example/doc.pdf"

SAMPLE_RAW_DESCRIPTOR: dict[str, object] = {
    "documentId": "doc_abc123",
    "organizationId": "org_xyz",
    "projectId": "proj_42",
    "projectSlug": "billing",
    "templateId": "tpl_invoice_v1",
    "templateSlug": "invoice",
    "environment": "live",
    "apiKeyId": "key_live_abc",
    "format": "A4",
    "orientation": "portrait",
    "locale": "en-US",
    "pageCount": 2,
    "sizeBytes": 38421,
    "createdAt": "2026-04-30T19:45:22Z",
    "metadata": {},
    "presignedPdfUrl": PRESIGNED_URL,
    "expiresAt": "2026-04-30T20:00:22Z",
}

SAMPLE_THUMBNAIL: dict[str, object] = {
    "page": 1,
    "width": 840,
    "height": 1188,
    "contentType": "image/png",
    "data": "iVBORw0KGgoAAAANSU=",
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("poli_page._client.sleep_at_least", lambda _s: None)


@pytest.fixture
def client() -> PoliPage:
    return PoliPage(api_key="pp_sandbox_abc", base_url=TEST_BASE_URL)


class TestDocumentsGet:
    @respx.mock
    def test_gets_correct_path(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(200, json=SAMPLE_RAW_DESCRIPTOR)
        )
        doc = client.documents.get("doc_abc123")
        assert route.called
        assert route.calls.last.request.method == "GET"
        assert isinstance(doc, DocumentDescriptor)
        assert doc.document_id == "doc_abc123"
        assert doc.template_slug == "invoice"

    @respx.mock
    def test_descriptor_carries_delete_after_and_storage(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(
                200,
                json={
                    **SAMPLE_RAW_DESCRIPTOR,
                    "deleteAfter": "2026-12-27T10:00:00.000Z",
                    "storage": "ephemeral",
                },
            )
        )
        doc = client.documents.get("doc_abc123")
        assert doc.delete_after == "2026-12-27T10:00:00.000Z"
        assert doc.storage == "ephemeral"

    @respx.mock
    def test_url_encodes_special_chars(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc%2Fwith%2Fslashes").mock(
            return_value=httpx.Response(200, json=SAMPLE_RAW_DESCRIPTOR)
        )
        client.documents.get("doc/with/slashes")
        assert route.called

    @respx.mock
    def test_sends_no_body(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(200, json=SAMPLE_RAW_DESCRIPTOR)
        )
        client.documents.get("doc_abc123")
        assert route.calls.last.request.content == b""

    @respx.mock
    def test_sends_no_idempotency_key(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(200, json=SAMPLE_RAW_DESCRIPTOR)
        )
        client.documents.get("doc_abc123")
        # GETs are idempotent by HTTP semantics — no Idempotency-Key needed.
        assert "Idempotency-Key" not in route.calls.last.request.headers

    @respx.mock
    def test_returned_descriptor_can_download_pdf(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(200, json=SAMPLE_RAW_DESCRIPTOR)
        )
        respx.get(PRESIGNED_URL).mock(return_value=httpx.Response(200, content=b"%PDF-1.4 fresh"))
        doc = client.documents.get("doc_abc123")
        pdf = doc.download_pdf()
        assert pdf.startswith(b"%PDF")

    @respx.mock
    def test_404_raises_not_found_error(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/missing").mock(
            return_value=httpx.Response(404, json={"code": "DOCUMENT_NOT_FOUND"})
        )
        with pytest.raises(NotFoundError) as excinfo:
            client.documents.get("missing")
        assert excinfo.value.code == "DOCUMENT_NOT_FOUND"
        assert excinfo.value.status == 404

    @respx.mock
    def test_410_raises_gone_error(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/deleted").mock(
            return_value=httpx.Response(410, json={"error": "DOCUMENT_GONE"})
        )
        with pytest.raises(GoneError) as excinfo:
            client.documents.get("deleted")
        assert excinfo.value.status == 410
        assert excinfo.value.code == "DOCUMENT_GONE"


class TestDocumentsPreview:
    @respx.mock
    def test_returns_html_and_page_count(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/preview").mock(
            return_value=httpx.Response(
                200,
                content=b"<p>stored preview</p>",
                headers={
                    "Content-Type": "text/html; charset=utf-8",
                    "X-Document-Page-Count": "4",
                },
            )
        )
        result = client.documents.preview("doc_abc123")
        assert route.called
        assert isinstance(result, DocumentPreviewResult)
        assert result.html == "<p>stored preview</p>"
        assert result.page_count == 4

    @respx.mock
    def test_defaults_page_count_to_zero_when_header_missing(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/preview").mock(
            return_value=httpx.Response(
                200,
                content=b"<p>x</p>",
                headers={"Content-Type": "text/html; charset=utf-8"},
            )
        )
        result = client.documents.preview("doc_abc123")
        assert result.page_count == 0

    @respx.mock
    def test_defaults_page_count_to_zero_when_header_unparseable(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/preview").mock(
            return_value=httpx.Response(
                200,
                content=b"<p>x</p>",
                headers={
                    "Content-Type": "text/html; charset=utf-8",
                    "X-Document-Page-Count": "not a number",
                },
            )
        )
        result = client.documents.preview("doc_abc123")
        assert result.page_count == 0

    @respx.mock
    def test_url_encodes_special_chars(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc%2Fwith%2Fslashes/preview").mock(
            return_value=httpx.Response(
                200,
                content=b"<p>x</p>",
                headers={
                    "Content-Type": "text/html; charset=utf-8",
                    "X-Document-Page-Count": "1",
                },
            )
        )
        client.documents.preview("doc/with/slashes")
        assert route.called

    @respx.mock
    def test_sends_no_body(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/preview").mock(
            return_value=httpx.Response(
                200,
                content=b"<p>x</p>",
                headers={
                    "Content-Type": "text/html; charset=utf-8",
                    "X-Document-Page-Count": "1",
                },
            )
        )
        client.documents.preview("doc_abc123")
        assert route.calls.last.request.content == b""


class TestDocumentsThumbnails:
    @respx.mock
    def test_posts_with_options_wrapped(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": [SAMPLE_THUMBNAIL]})
        )
        client.documents.thumbnails("doc_abc123", {"short_side": 840, "format": "png"})
        assert route.calls.last.request.method == "POST"
        body = json.loads(route.calls.last.request.read())
        assert body == {"thumbnails": {"shortSide": 840, "format": "png"}}

    @respx.mock
    def test_forwards_all_options_inside_wrap(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": []})
        )
        client.documents.thumbnails(
            "doc_abc123",
            {"short_side": 320, "format": "jpeg", "quality": 85, "pages": [1, 2, 3]},
        )
        body = json.loads(route.calls.last.request.read())
        assert body["thumbnails"] == {
            "shortSide": 320,
            "format": "jpeg",
            "quality": 85,
            "pages": [1, 2, 3],
        }

    @respx.mock
    def test_no_options_sends_empty_body(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": [SAMPLE_THUMBNAIL]})
        )
        thumbs = client.documents.thumbnails("doc_abc123")
        assert json.loads(route.calls.last.request.read()) == {}
        assert len(thumbs) == 1

    @respx.mock
    def test_empty_options_send_empty_body(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": []})
        )
        client.documents.thumbnails("doc_abc123", {})
        assert json.loads(route.calls.last.request.read()) == {}

    @respx.mock
    def test_webp_format_accepted(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": []})
        )
        client.documents.thumbnails("doc_abc123", {"format": "webp"})
        assert json.loads(route.calls.last.request.read()) == {"thumbnails": {"format": "webp"}}

    @respx.mock
    def test_out_of_range_options_are_not_checked_client_side(self, client: PoliPage) -> None:
        # Bounds belong to the API (400 VALIDATION_ERROR); the SDK forwards as-is.
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(400, json={"error": "VALIDATION_ERROR"})
        )
        with pytest.raises(BadRequestError) as excinfo:
            client.documents.thumbnails("doc_abc123", {"short_side": 5000, "quality": 0})
        assert excinfo.value.code == "VALIDATION_ERROR"
        assert json.loads(route.calls.last.request.read()) == {
            "thumbnails": {"shortSide": 5000, "quality": 0}
        }

    @respx.mock
    def test_unknown_option_keys_and_timeout_are_not_sent(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": []})
        )
        client.documents.thumbnails(
            "doc_abc123",
            {"short_side": 100, "timeout": 5.0, "height": 9},  # type: ignore[typeddict-unknown-key]
        )
        assert json.loads(route.calls.last.request.read()) == {"thumbnails": {"shortSide": 100}}

    @respx.mock
    def test_unwraps_response_and_returns_list(self, client: PoliPage) -> None:
        respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(
                200,
                json={"thumbnails": [SAMPLE_THUMBNAIL, {**SAMPLE_THUMBNAIL, "page": 2}]},
            )
        )
        thumbs = client.documents.thumbnails("doc_abc123", {"short_side": 840})
        assert len(thumbs) == 2
        assert isinstance(thumbs[0], Thumbnail)
        assert thumbs[0].page == 1
        assert thumbs[1].page == 2
        assert thumbs[0].content_type == "image/png"  # camelCase → snake_case
        assert thumbs[0].data == "iVBORw0KGgoAAAANSU="
        assert thumbs[0].width == 840
        assert thumbs[0].height == 1188

    @respx.mock
    def test_url_encodes_special_chars(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc%2Fwith%2Fslashes/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": []})
        )
        client.documents.thumbnails("doc/with/slashes", {"short_side": 100})
        assert route.called

    @respx.mock
    def test_sets_idempotency_key_header(self, client: PoliPage) -> None:
        route = respx.post(f"{TEST_BASE_URL}/v1/documents/doc_abc123/thumbnails").mock(
            return_value=httpx.Response(200, json={"thumbnails": []})
        )
        client.documents.thumbnails("doc_abc123", {"short_side": 100})
        # POST is state-mutating: auto-generated UUID4 idempotency key.
        idem = route.calls.last.request.headers["Idempotency-Key"]
        assert len(idem) == 36


class TestDocumentsDelete:
    @respx.mock
    def test_deletes_correct_path(self, client: PoliPage) -> None:
        route = respx.delete(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(204)
        )
        client.documents.delete("doc_abc123")
        assert route.called
        assert route.calls.last.request.method == "DELETE"

    @respx.mock
    def test_returns_none(self, client: PoliPage) -> None:
        respx.delete(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(204)
        )
        result = client.documents.delete("doc_abc123")
        assert result is None

    @respx.mock
    def test_sends_no_body(self, client: PoliPage) -> None:
        route = respx.delete(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(204)
        )
        client.documents.delete("doc_abc123")
        assert route.calls.last.request.content == b""

    @respx.mock
    def test_url_encodes_special_chars(self, client: PoliPage) -> None:
        route = respx.delete(f"{TEST_BASE_URL}/v1/documents/doc%2Fwith%2Fslashes").mock(
            return_value=httpx.Response(204)
        )
        client.documents.delete("doc/with/slashes")
        assert route.called

    @respx.mock
    def test_redelete_resolves_on_204(self, client: PoliPage) -> None:
        # Deletes are idempotent: the API answers 204 for an already-deleted document.
        route = respx.delete(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(204)
        )
        first = client.documents.delete("doc_abc123")
        second = client.documents.delete("doc_abc123")
        assert first is None
        assert second is None
        assert route.call_count == 2

    @respx.mock
    def test_404_raises_not_found_error(self, client: PoliPage) -> None:
        respx.delete(f"{TEST_BASE_URL}/v1/documents/missing").mock(
            return_value=httpx.Response(404, json={"error": "DOCUMENT_NOT_FOUND"})
        )
        with pytest.raises(NotFoundError) as excinfo:
            client.documents.delete("missing")
        assert excinfo.value.status == 404
        assert excinfo.value.code == "DOCUMENT_NOT_FOUND"


# ---------------------------------------------------------------------------
# Document integrity (sdk-specification.md §7.7, §7.8)
# ---------------------------------------------------------------------------

SHA256_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
SHA256_EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
VERIFY_URL = f"{TEST_BASE_URL}/v1/integrity/verify"

SAMPLE_MATCHES: dict[str, Any] = {
    "matches": [
        {
            "documentId": "doc_abc123",
            "projectSlug": "billing",
            "templateSlug": "invoice",
            "environment": "sandbox",
            "createdAt": "2026-04-30T19:45:22Z",
            "state": "available",
        },
        {
            "documentId": "doc_old",
            "projectSlug": None,
            "templateSlug": None,
            "environment": "sandbox",
            "createdAt": "2026-03-01T10:00:00Z",
            "state": "deleted",
        },
    ]
}

SAMPLE_PROOF: dict[str, Any] = {
    "proof": {
        "iss": "https://api.poli.page",
        "iat": 1796380000,
        "type": "poli-page.document-proof",
        "version": 1,
        "document": {
            "id": "doc_abc123",
            "organizationId": "org_xyz",
            "projectId": "proj_42",
            "projectSlug": "billing",
            "templateSlug": "invoice",
            "environment": "sandbox",
            "createdAt": "2026-04-30T19:45:22Z",
            "pageCount": 2,
            "sizeBytes": 38421,
            "format": "A4",
            "state": "available",
        },
        "hashes": {"pdfSha256": SHA256_ABC, "dataSha256": None, "bundleHash": None},
        "engineVersion": None,
    },
    "jws": "eyJhbGciOiJFUzI1NiJ9.e30.c2ln",
}


def _sent_body(route: respx.Route) -> object:
    return json.loads(route.calls.last.request.content)


class TestDescriptorSha256:
    @respx.mock
    def test_reads_a_sha256(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(200, json={**SAMPLE_RAW_DESCRIPTOR, "sha256": SHA256_ABC})
        )
        assert client.documents.get("doc_abc123").sha256 == SHA256_ABC

    @respx.mock
    def test_reads_a_null_sha256(self, client: PoliPage) -> None:
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(200, json={**SAMPLE_RAW_DESCRIPTOR, "sha256": None})
        )
        assert client.documents.get("doc_abc123").sha256 is None

    @respx.mock
    def test_reads_a_descriptor_with_no_sha256_key(self, client: PoliPage) -> None:
        # An API older than 0.19 does not send the field.
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123").mock(
            return_value=httpx.Response(200, json=SAMPLE_RAW_DESCRIPTOR)
        )
        assert client.documents.get("doc_abc123").sha256 is None


class TestDocumentsProof:
    @respx.mock
    def test_gets_the_proof_path_without_an_idempotency_key(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/proof").mock(
            return_value=httpx.Response(200, json=SAMPLE_PROOF)
        )
        result = client.documents.proof("doc_abc123")
        assert route.calls.last.request.method == "GET"
        assert "idempotency-key" not in route.calls.last.request.headers
        assert isinstance(result, DocumentProofResult)
        assert result.jws == "eyJhbGciOiJFUzI1NiJ9.e30.c2ln"
        assert result.proof.iss == "https://api.poli.page"
        assert result.proof.iat == 1796380000
        assert result.proof.version == 1
        assert result.proof.document.page_count == 2
        assert result.proof.document.template_slug == "invoice"
        assert result.proof.hashes.pdf_sha256 == SHA256_ABC
        assert result.proof.hashes.data_sha256 is None
        assert result.proof.engine_version is None

    @respx.mock
    def test_url_encodes_the_id_into_one_segment(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc%20a%2Fb/proof").mock(
            return_value=httpx.Response(200, json=SAMPLE_PROOF)
        )
        client.documents.proof("doc a/b")
        assert route.called

    @respx.mock
    def test_unknown_values_and_fields_are_read_not_rejected(self, client: PoliPage) -> None:
        body = json.loads(json.dumps(SAMPLE_PROOF))
        body["proof"]["version"] = 2
        body["proof"]["seal"] = {"day": "2026-12-04"}
        body["proof"]["document"]["state"] = "sealed"
        respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/proof").mock(
            return_value=httpx.Response(200, json=body)
        )
        result = client.documents.proof("doc_abc123")
        assert result.proof.version == 2
        assert result.proof.document.state == "sealed"
        assert not hasattr(result.proof, "seal")

    @respx.mock
    def test_a_200_that_is_not_json_is_invalid_response(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/proof").mock(
            return_value=httpx.Response(200, text="not json")
        )
        with pytest.raises(PoliPageError) as excinfo:
            client.documents.proof("doc_abc123")
        assert excinfo.value.code == "invalid_response"
        assert excinfo.value.is_retryable() is False
        assert route.call_count == 1

    @respx.mock
    def test_proof_not_available_is_not_retried(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/proof").mock(
            return_value=httpx.Response(404, json={"error": "PROOF_NOT_AVAILABLE"})
        )
        with pytest.raises(NotFoundError) as excinfo:
            client.documents.proof("doc_abc123")
        assert excinfo.value.code == "PROOF_NOT_AVAILABLE"
        assert route.call_count == 1

    @respx.mock
    def test_proof_signing_unavailable_is_retried_like_any_5xx(self, client: PoliPage) -> None:
        route = respx.get(f"{TEST_BASE_URL}/v1/documents/doc_abc123/proof").mock(
            side_effect=[
                httpx.Response(503, json={"error": "PROOF_SIGNING_UNAVAILABLE"}),
                httpx.Response(200, json=SAMPLE_PROOF),
            ]
        )
        assert client.documents.proof("doc_abc123").jws.count(".") == 2
        assert route.call_count == 2


class TestDocumentsVerify:
    @respx.mock
    def test_posts_the_hash_with_an_idempotency_key(self, client: PoliPage) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=SAMPLE_MATCHES))
        result = client.documents.verify(SHA256_ABC)
        assert route.calls.last.request.method == "POST"
        assert _sent_body(route) == {"sha256": SHA256_ABC}
        assert "idempotency-key" in route.calls.last.request.headers
        assert isinstance(result, VerifyResult)
        assert [m.document_id for m in result.matches] == ["doc_abc123", "doc_old"]
        assert result.matches[0] == IntegrityMatch(
            document_id="doc_abc123",
            project_slug="billing",
            template_slug="invoice",
            environment="sandbox",
            created_at="2026-04-30T19:45:22Z",
            state="available",
        )
        assert result.matches[1].project_slug is None
        assert result.matches[1].state == "deleted"

    @respx.mock
    def test_no_match_is_an_empty_list(self, client: PoliPage) -> None:
        respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        assert client.documents.verify("0" * 64).matches == []

    @respx.mock
    def test_sends_the_value_as_given_without_validating_it(self, client: PoliPage) -> None:
        route = respx.post(VERIFY_URL).mock(
            return_value=httpx.Response(400, json={"error": "VALIDATION_ERROR"})
        )
        with pytest.raises(BadRequestError) as excinfo:
            client.documents.verify("ABC")
        assert _sent_body(route) == {"sha256": "ABC"}
        assert excinfo.value.code == "VALIDATION_ERROR"

    @respx.mock
    def test_an_unknown_state_comes_back_unchanged(self, client: PoliPage) -> None:
        body = json.loads(json.dumps(SAMPLE_MATCHES))
        body["matches"][0]["state"] = "sealed"
        respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=body))
        assert client.documents.verify(SHA256_ABC).matches[0].state == "sealed"


class TestDocumentsVerifyBytes:
    @respx.mock
    def test_sends_the_sha256_of_the_bytes_abc(self, client: PoliPage) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=SAMPLE_MATCHES))
        result = client.documents.verify_bytes(b"abc")
        assert _sent_body(route) == {"sha256": SHA256_ABC}
        assert len(result.matches) == 2

    @respx.mock
    def test_sends_the_sha256_of_zero_bytes(self, client: PoliPage) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        client.documents.verify_bytes(b"")
        assert _sent_body(route) == {"sha256": SHA256_EMPTY}

    @respx.mock
    def test_accepts_a_bytearray(self, client: PoliPage) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        client.documents.verify_bytes(bytearray(b"abc"))
        assert _sent_body(route) == {"sha256": SHA256_ABC}

    @respx.mock
    def test_hashes_only_the_view_of_a_larger_buffer(self, client: PoliPage) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        client.documents.verify_bytes(memoryview(b"xxabcyy")[2:5])
        assert _sent_body(route) == {"sha256": SHA256_ABC}

    @respx.mock
    def test_hashes_a_wide_view_by_its_bytes(self, client: PoliPage) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        client.documents.verify_bytes(memoryview(b"abcd").cast("H"))
        assert _sent_body(route) == {"sha256": hashlib.sha256(b"abcd").hexdigest()}


class TestDocumentsVerifyFile:
    @respx.mock
    def test_sends_the_sha256_of_the_file_and_returns_the_matches(
        self, client: PoliPage, tmp_path: Path
    ) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=SAMPLE_MATCHES))
        path = tmp_path / "abc.pdf"
        path.write_bytes(b"abc")
        result = client.documents.verify_file(path)
        assert _sent_body(route) == {"sha256": SHA256_ABC}
        assert [m.document_id for m in result.matches] == ["doc_abc123", "doc_old"]

    @respx.mock
    def test_accepts_a_str_path(self, client: PoliPage, tmp_path: Path) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        path = tmp_path / "abc.pdf"
        path.write_bytes(b"abc")
        client.documents.verify_file(str(path))
        assert _sent_body(route) == {"sha256": SHA256_ABC}

    @respx.mock
    def test_reads_a_file_larger_than_one_chunk(self, client: PoliPage, tmp_path: Path) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        data = bytes(range(256)) * 20_000  # 5 MB: several chunks
        path = tmp_path / "big.pdf"
        path.write_bytes(data)
        client.documents.verify_file(path)
        assert _sent_body(route) == {"sha256": hashlib.sha256(data).hexdigest()}

    @respx.mock
    def test_follows_a_symbolic_link_to_a_regular_file(
        self, client: PoliPage, tmp_path: Path
    ) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json={"matches": []}))
        target = tmp_path / "abc.pdf"
        target.write_bytes(b"abc")
        link = tmp_path / "link.pdf"
        try:
            link.symlink_to(target)
        except OSError:
            pytest.skip("symbolic links are not available here")
        client.documents.verify_file(link)
        assert _sent_body(route) == {"sha256": SHA256_ABC}

    @respx.mock
    def test_a_path_that_does_not_exist_is_io_error_and_sends_no_request(
        self, client: PoliPage, tmp_path: Path
    ) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=SAMPLE_MATCHES))
        missing = tmp_path / "missing.pdf"
        with pytest.raises(PoliPageError) as excinfo:
            client.documents.verify_file(missing)
        err = excinfo.value
        assert err.code == "io_error"
        assert err.status is None
        assert err.message.startswith("Failed to read file: ")
        assert (
            err.message
            == f"Failed to read file: {missing}: {getattr(err.__cause__, 'strerror', None)}"
        )  # the OS text differs per platform
        assert isinstance(err.__cause__, FileNotFoundError)
        assert err.is_retryable() is False
        assert route.call_count == 0

    @respx.mock
    def test_a_directory_is_io_error_not_a_regular_file_and_sends_no_request(
        self, client: PoliPage, tmp_path: Path
    ) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=SAMPLE_MATCHES))
        with pytest.raises(PoliPageError) as excinfo:
            client.documents.verify_file(tmp_path)
        err = excinfo.value
        assert err.code == "io_error"
        assert err.status is None
        assert err.message == f"Failed to read file: {tmp_path}: not a regular file"
        assert err.is_retryable() is False
        assert route.call_count == 0

    @pytest.mark.skipif(sys.platform == "win32", reason="no FIFOs on Windows")
    @respx.mock
    def test_a_fifo_is_io_error_at_once_and_is_never_opened(
        self, client: PoliPage, tmp_path: Path
    ) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=SAMPLE_MATCHES))
        fifo = tmp_path / "pipe"
        os.mkfifo(fifo)
        outcome: list[Exception | None] = []

        def attempt() -> None:
            try:
                client.documents.verify_file(fifo)
                outcome.append(None)
            except Exception as exc:
                outcome.append(exc)

        worker = threading.Thread(target=attempt, daemon=True)
        worker.start()
        worker.join(timeout=2)
        if worker.is_alive():
            # Release the reader stuck in open(): opening for write completes its open.
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            worker.join(timeout=2)
            pytest.fail("verify_file opened the FIFO and waited for a writer")
        err = outcome[0]
        assert isinstance(err, PoliPageError)
        assert err.code == "io_error"
        assert err.status is None
        assert err.message == f"Failed to read file: {fifo}: not a regular file"
        assert route.call_count == 0

    @pytest.mark.skipif(
        sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
        reason="file permissions are not enforced here",
    )
    @respx.mock
    def test_an_unreadable_file_is_io_error_and_sends_no_request(
        self, client: PoliPage, tmp_path: Path
    ) -> None:
        route = respx.post(VERIFY_URL).mock(return_value=httpx.Response(200, json=SAMPLE_MATCHES))
        path = tmp_path / "locked.pdf"
        path.write_bytes(b"abc")
        path.chmod(0)
        try:
            with pytest.raises(PoliPageError) as excinfo:
                client.documents.verify_file(path)
        finally:
            path.chmod(0o600)
        err = excinfo.value
        assert err.code == "io_error"
        assert err.message == f"Failed to read file: {path}: Permission denied"
        assert isinstance(err.__cause__, PermissionError)
        assert route.call_count == 0


class TestDescriptorConstruction:
    """A descriptor built without `sha256` (code written before 0.19) keeps working."""

    _FIELDS: ClassVar[dict[str, Any]] = {
        "document_id": "doc_1",
        "organization_id": "org_1",
        "project_id": None,
        "project_slug": None,
        "template_id": None,
        "template_slug": None,
        "environment": "sandbox",
        "api_key_id": None,
        "format": "A4",
        "orientation": None,
        "locale": None,
        "page_count": 1,
        "size_bytes": 10,
        "created_at": "2026-01-01T00:00:00Z",
        "metadata": {},
        "presigned_pdf_url": "https://example.test/doc.pdf",
        "expires_at": "2026-01-01T00:15:00Z",
    }

    def test_sha256_defaults_to_none(self) -> None:
        descriptor = DocumentDescriptor(**self._FIELDS)
        assert descriptor.sha256 is None

    def test_async_sha256_defaults_to_none(self) -> None:
        from poli_page import AsyncDocumentDescriptor

        descriptor = AsyncDocumentDescriptor(**self._FIELDS)
        assert descriptor.sha256 is None

    def test_sha256_can_still_be_given(self) -> None:
        descriptor = DocumentDescriptor(**self._FIELDS, sha256="a" * 64)
        assert descriptor.sha256 == "a" * 64
