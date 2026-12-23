from poli_page import PoliPage

def on_retry(event):
    print(f"retry attempt={event.attempt} in {event.delay_ms:.0f} ms: {event.reason.code}")

def on_error(err):
    print(f"error {err.code} {err.request_id or ''}: {err.message}")

client = PoliPage(on_retry=on_retry, on_error=on_error)

pdf = client.render.pdf({
    "project": "billing",
    "template": "invoice",
    "data": {"invoiceNumber": "INV-001", "total": 1280},
})
