from poli_page import PoliPage, PoliPageError, RateLimitError

client = PoliPage()

try:
    pdf: bytes | None = client.render.pdf({
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001", "total": 1280},
    })
except RateLimitError:
    # RATE_LIMIT_EXCEEDED outlasted the retries, or QUOTA_EXCEEDED / OVERAGE_CAP_EXCEEDED,
    # which the SDK never retries: queue the job for later.
    pdf = None
except PoliPageError as err:
    print(f"render failed: {err.code} ({err.request_id})")
    raise
