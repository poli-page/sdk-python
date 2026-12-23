from poli_page import PoliPage

client = PoliPage()

doc = client.render.document(
    {"project": "billing", "template": "invoice", "data": {"invoiceNumber": "INV-001"}}
)

# An ephemeral document is gone from delete_after on; None means the API did not say.
if doc.storage != "permanent":
    pdf = doc.download_pdf()
