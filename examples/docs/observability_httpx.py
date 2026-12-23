import time

import httpx
from poli_page import PoliPage

def on_request(request: httpx.Request) -> None:
    request.extensions["started_at"] = time.perf_counter()
    print(f"-> {request.method} {request.url}")

def on_response(response: httpx.Response) -> None:
    # `response.elapsed` is not set yet here: the body is still unread.
    elapsed_ms = (time.perf_counter() - response.request.extensions["started_at"]) * 1000
    print(f"<- {response.status_code} in {elapsed_ms:.0f}ms")

http = httpx.Client(
    timeout=60.0,  # an injected client keeps its own timeout, and httpx's default is 5 s
    event_hooks={"request": [on_request], "response": [on_response]},
)
client = PoliPage(http_client=http)

pdf = client.render.pdf({
    "project": "billing",
    "template": "invoice",
    "data": {"invoiceNumber": "INV-001", "total": 1280},
})
