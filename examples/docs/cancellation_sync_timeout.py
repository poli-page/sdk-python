from poli_page import PoliPage, APITimeoutError

client = PoliPage(timeout=5.0, max_retries=0)

try:
    pdf = client.render.pdf({
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001", "total": 1280},
    })
except APITimeoutError:
    print("render took longer than 5 seconds")
