"""`auth.*` namespaces — sync and async.

`whoami` answers `GET /v1/me`: who the API key is, its organization and how it authenticated.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from poli_page._constants import PATH_ME
from poli_page.types import Identity, IdentityAuth, IdentityKey, IdentityOrg

if TYPE_CHECKING:
    from poli_page._async_client import AsyncPoliPage
    from poli_page._client import PoliPage


class AuthSync:
    """Implements `client.auth` for the sync client."""

    def __init__(self, client: PoliPage) -> None:
        self._client = client

    def whoami(self) -> Identity:
        """Return the identity of the API key: its `auth`, `key` and `org`.

        A key the API rejects raises the usual authentication error
        (`MISSING_API_KEY`, `INVALID_API_KEY`, `API_KEY_EXPIRED`, ...).
        """
        raw = self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "GET", PATH_ME, body=None, idempotency_key=None
        )
        return _make_identity(raw)


class AuthAsync:
    """Implements `client.auth` for the async client."""

    def __init__(self, client: AsyncPoliPage) -> None:
        self._client = client

    async def whoami(self) -> Identity:
        raw = await self._client._request_json(  # pyright: ignore[reportPrivateUsage]
            "GET", PATH_ME, body=None, idempotency_key=None
        )
        return _make_identity(raw)


def _make_identity(raw: dict[str, Any]) -> Identity:
    """Read `{ auth, key, org }`; any other field (such as `user`) is dropped."""
    auth = cast(dict[str, Any], raw["auth"])
    key = cast(dict[str, Any], raw["key"])
    org = cast(dict[str, Any], raw["org"])
    return Identity(
        auth=IdentityAuth(
            environment=cast(str, auth["environment"]),
            expires_at=cast("str | None", auth.get("expiresAt")),
            key_type=cast(str, auth["keyType"]),
            mode=cast(str, auth["mode"]),
            projects=cast("list[str] | None", auth.get("projects")),
            role=cast("str | None", auth.get("role")),
            service_account=cast("dict[str, Any] | None", auth.get("serviceAccount")),
        ),
        key=IdentityKey(
            id=cast(str, key["id"]),
            name=cast(str, key["name"]),
            prefix=cast(str, key["prefix"]),
            preview=cast(str, key["preview"]),
            created_at=cast(str, key["createdAt"]),
            last_used_at=cast("str | None", key.get("lastUsedAt")),
        ),
        org=IdentityOrg(
            id=cast(str, org["id"]),
            name=cast(str, org["name"]),
            slug=cast(str, org["slug"]),
            tier=cast(str, org["tier"]),
            lifecycle_status=cast(str, org["lifecycleStatus"]),
        ),
    )
