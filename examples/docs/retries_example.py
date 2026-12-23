from poli_page import PoliPage

client = PoliPage(max_retries=4, retry_delay=0.25)

pdf = client.render.pdf({
    "project": "billing",
    "template": "invoice",
    "data": {"invoiceNumber": "INV-001", "total": 1280},
})
