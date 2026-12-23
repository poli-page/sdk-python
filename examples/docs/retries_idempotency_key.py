from poli_page import PoliPage

client = PoliPage()

pdf = client.render.pdf({
    "project": "billing",
    "template": "invoice",
    "data": {"invoiceNumber": "INV-001", "total": 1280},
    "idempotency_key": "invoice-INV-001-v1",
})
