# Demonstrates: client.render.pdf_stream(input) — stream a rendered PDF in chunks.
from poli_page import PoliPage

client = PoliPage()

# `pdf_stream` returns a context manager yielding chunks of bytes.
with client.render.pdf_stream(
    {
        "project": "billing",
        "template": "invoice",
        "data": {"invoiceNumber": "INV-001", "total": 1280},
    }
) as chunks:
    with open("invoice.pdf", "wb") as fh:
        for chunk in chunks:
            # Write to a file, an upload or an HTTP response: memory stays bounded.
            fh.write(chunk)
