"""Unit tests for `auth.whoami` (`GET /v1/me`), sync and async."""

from __future__ import annotations

import dataclasses
from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from poli_page import AsyncPoliPage, AuthenticationError, Identity, PoliPage

TEST_BASE_URL = "https://test.example"
ME_URL = f"{TEST_BASE_URL}/v1/me"

SAMPLE_RAW_IDENTITY: dict[str, object] = {
    "auth": {
        "environment": "sandbox",
        "expiresAt": "2027-03-01T00:00:00.000Z",
        "keyType": "standard",
        "mode": "api-key",
        "projects": ["billing"],
        "role": "editor",
        "serviceAccount": None,
    },
    "key": {
        "createdAt": "2026-09-29T10:00:00.000Z",
        "id": "key_1",
        "lastUsedAt": None,
        "name": "Billing service",
        "prefix": "pp_sandbox_",
        "preview": "pp_sandbox_3f9a...d7e8",
    },
    "org": {
        "id": "org_1",
        "lifecycleStatus": "active",
        "name": "Acme",
        "slug": "acme",
        "tier": "pro",
    },
    "user": None,
}


def _assert_identity(identity: Identity) -> None:
    assert isinstance(identity, Identity)
    assert identity.auth.environment == "sandbox"
    assert identity.auth.expires_at == "2027-03-01T00:00:00.000Z"
    assert identity.auth.key_type == "standard"
    assert identity.auth.mode == "api-key"
    assert identity.auth.projects == ["billing"]
    assert identity.auth.role == "editor"
    assert identity.auth.service_account is None
    assert identity.key.id == "key_1"
    assert identity.key.name == "Billing service"
    assert identity.key.prefix == "pp_sandbox_"
    assert identity.key.preview == "pp_sandbox_3f9a...d7e8"
    assert identity.key.created_at == "2026-09-29T10:00:00.000Z"
    assert identity.key.last_used_at is None
    assert identity.org.id == "org_1"
    assert identity.org.name == "Acme"
    assert identity.org.slug == "acme"
    assert identity.org.tier == "pro"
    assert identity.org.lifecycle_status == "active"
    # The API's `user` is not part of the SDK's identity.
    assert {f.name for f in dataclasses.fields(identity)} == {"auth", "key", "org"}


_INVALID_KEY = httpx.Response(
    401, json={"error": "INVALID_API_KEY", "detail": "bad key", "requestId": "req_1"}
)


@pytest.fixture
def client() -> PoliPage:
    return PoliPage(api_key="pp_sandbox_abc", base_url=TEST_BASE_URL)


@pytest.fixture
async def async_client() -> AsyncIterator[AsyncPoliPage]:
    async with AsyncPoliPage(api_key="pp_sandbox_abc", base_url=TEST_BASE_URL) as c:
        yield c


class TestWhoami:
    @respx.mock
    def test_gets_me_and_reads_auth_key_and_org(self, client: PoliPage) -> None:
        route = respx.get(ME_URL).mock(return_value=httpx.Response(200, json=SAMPLE_RAW_IDENTITY))
        _assert_identity(client.auth.whoami())
        request = route.calls.last.request
        assert request.headers["Authorization"] == "Bearer pp_sandbox_abc"
        assert "Idempotency-Key" not in request.headers

    @respx.mock
    def test_invalid_key_raises_authentication_error(self, client: PoliPage) -> None:
        respx.get(ME_URL).mock(return_value=_INVALID_KEY)
        with pytest.raises(AuthenticationError) as excinfo:
            client.auth.whoami()
        assert excinfo.value.code == "INVALID_API_KEY"
        assert excinfo.value.status == 401


class TestAsyncWhoami:
    @respx.mock
    async def test_gets_me_and_reads_auth_key_and_org(self, async_client: AsyncPoliPage) -> None:
        respx.get(ME_URL).mock(return_value=httpx.Response(200, json=SAMPLE_RAW_IDENTITY))
        _assert_identity(await async_client.auth.whoami())

    @respx.mock
    async def test_invalid_key_raises_authentication_error(
        self, async_client: AsyncPoliPage
    ) -> None:
        respx.get(ME_URL).mock(return_value=_INVALID_KEY)
        with pytest.raises(AuthenticationError) as excinfo:
            await async_client.auth.whoami()
        assert excinfo.value.code == "INVALID_API_KEY"
