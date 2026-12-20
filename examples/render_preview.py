# Demonstrates: client.render.preview(input) - paginated HTML and page count, nothing stored.
from poli_page import PoliPage

client = PoliPage()

preview = client.render.preview(
    {"project": "billing", "template": "invoice", "data": {"invoiceNumber": "INV-001"}}
)

print(f"Preview: {preview.page_count} pages, HTML length {len(preview.html)}")
