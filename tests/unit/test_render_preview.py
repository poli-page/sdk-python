"""Unit tests for `render.preview` (`POST /v1/preview`), sync and async.

The answer is `text/html` with the page count in `X-Document-Page-Count`, like
`documents.preview`; nothing is stored.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from poli_page import (
    AsyncPoliPage,
    DocumentPreviewResult,
    PoliPage,
    PoliPageError,
)
from poli_page.types import RenderInput

TEST_BASE_URL = "https://test.example"
PREVIEW_URL = f"{TEST_BASE_URL}/v1/preview"

PROJECT_MODE_INPUT: RenderInput = {
    "project": "billing",
    "template": "invoice",
    "data": {"name": "Test"},
}


def _html_response(page_count: str | None = "2") -> httpx.Response:
    headers = {"Content-Type": "text/html; charset=utf-8"}
    if page_count is not None:
        headers["X-Document-Page-Count"] = page_count
    return httpx.Response(200, content=b"<p>page 1</p><p>page 2</p>", headers=headers)


@pytest.fixture
def client() -> PoliPage:
    return PoliPage(api_key="pp_sandbox_abc", base_url=TEST_BASE_URL)


@pytest.fixture
async def async_client() -> AsyncIterator[AsyncPoliPage]:
    async with AsyncPoliPage(api_key="pp_sandbox_abc", base_url=TEST_BASE_URL) as c:
        yield c


class TestRenderPreview:
    @respx.mock
    def test_posts_the_render_body_and_returns_html_and_page_count(self, client: PoliPage) -> None:
        route = respx.post(PREVIEW_URL).mock(return_value=_html_response("2"))
        result = client.render.preview(
            {**PROJECT_MODE_INPUT, "idempotency_key": "k-1", "timeout": 5.0}
        )
        assert isinstance(result, DocumentPreviewResult)
        assert result.html == "<p>page 1</p><p>page 2</p>"
        assert result.page_count == 2
        request = route.calls.last.request
        assert json.loads(request.content) == {
            "project": "billing",
            "template": "invoice",
            "data": {"name": "Test"},
        }
        assert request.headers["Idempotency-Key"] == "k-1"
        assert request.headers["Authorization"] == "Bearer pp_sandbox_abc"

    @pytest.mark.parametrize("header", [None, "not a number"])
    @respx.mock
    def test_page_count_is_zero_when_the_header_is_missing_or_unparseable(
        self, client: PoliPage, header: str | None
    ) -> None:
        respx.post(PREVIEW_URL).mock(return_value=_html_response(header))
        assert client.render.preview(PROJECT_MODE_INPUT).page_count == 0

    @respx.mock
    def test_missing_project_rejected_locally(self, client: PoliPage) -> None:
        route = respx.post(PREVIEW_URL)
        with pytest.raises(PoliPageError) as excinfo:
            client.render.preview({"template": "invoice", "data": {}})  # type: ignore[arg-type]
        assert excinfo.value.code == "PROJECT_REQUIRED_FOR_DOCUMENT"
        assert not route.called

    @respx.mock
    def test_api_error_propagates(self, client: PoliPage) -> None:
        respx.post(PREVIEW_URL).mock(
            return_value=httpx.Response(400, json={"error": "MISSING_DATA", "detail": "no data"})
        )
        with pytest.raises(PoliPageError) as excinfo:
            client.render.preview(PROJECT_MODE_INPUT)
        assert excinfo.value.code == "MISSING_DATA"
        assert excinfo.value.status == 400


class TestAsyncRenderPreview:
    @respx.mock
    async def test_posts_the_render_body_and_returns_html_and_page_count(
        self, async_client: AsyncPoliPage
    ) -> None:
        route = respx.post(PREVIEW_URL).mock(return_value=_html_response("2"))
        result = await async_client.render.preview(PROJECT_MODE_INPUT)
        assert isinstance(result, DocumentPreviewResult)
        assert result.html == "<p>page 1</p><p>page 2</p>"
        assert result.page_count == 2
        assert json.loads(route.calls.last.request.content) == {
            "project": "billing",
            "template": "invoice",
            "data": {"name": "Test"},
        }

    @respx.mock
    async def test_page_count_is_zero_when_the_header_is_missing(
        self, async_client: AsyncPoliPage
    ) -> None:
        respx.post(PREVIEW_URL).mock(return_value=_html_response(None))
        assert (await async_client.render.preview(PROJECT_MODE_INPUT)).page_count == 0

    @respx.mock
    async def test_missing_project_rejected_locally(self, async_client: AsyncPoliPage) -> None:
        route = respx.post(PREVIEW_URL)
        with pytest.raises(PoliPageError) as excinfo:
            await async_client.render.preview(
                {"template": "invoice", "data": {}}  # type: ignore[arg-type]
            )
        assert excinfo.value.code == "PROJECT_REQUIRED_FOR_DOCUMENT"
        assert not route.called
