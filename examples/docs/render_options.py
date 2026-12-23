from poli_page import PoliPage

client = PoliPage()

invoice_pdf = client.render.pdf(
    {
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001", "total": 1280},
        "format": "A4",
        "orientation": "portrait",
        "metadata": {"customer_id": "cust_123"},
    }
)
