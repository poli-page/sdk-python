from poli_page import PoliPage

client = PoliPage()

# What Poli Page recorded when it generated the document (also for a deleted or expired one)
result = client.documents.proof("doc_abc123")
print(result.proof.hashes.pdf_sha256)  # SHA-256 of the PDF
print(result.proof.document.state)  # "available", "deleted" or "expired" today
print(result.jws)  # the same proof, signed by Poli Page (ES256, compact JWS)

# Is this PDF one of ours? Hashed on your machine; the file is never uploaded.
verified = client.documents.verify_file("invoice.pdf")  # or verify_bytes(pdf) / verify(sha256)
for match in verified.matches:  # newest first, empty when none
    print(match.document_id, match.state)
