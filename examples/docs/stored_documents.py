from poli_page import PoliPage

client = PoliPage()

# 1. Render and store
doc = client.render.document(
    {
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001"},
        "metadata": {"customer_id": "cust_123"},  # your own audit data
    }
)
# doc.document_id, doc.page_count, doc.size_bytes, doc.presigned_pdf_url, doc.metadata, ...

# 2. Save doc.document_id in your database
document_id = doc.document_id

# 3. Later, fetch a fresh presigned URL + download
fresh = client.documents.get(document_id)
pdf = fresh.download_pdf()

# 4. Generate thumbnails
thumbs = client.documents.thumbnails(document_id, {"short_side": 320, "format": "png"})

# 5. When done, soft-delete
client.documents.delete(document_id)
