# Demonstrates: client.documents.proof(id) - the proof of a document's generation.
from poli_page import PoliPage

client = PoliPage()

result = client.documents.proof("doc_abc123")

# The recorded hashes: the PDF's SHA-256, and the render's data and template
# bundle when they were recorded.
print(f"PDF SHA-256: {result.proof.hashes.pdf_sha256}")
print(f"Document state: {result.proof.document.state}")

# `jws` is the same payload signed by Poli Page (ES256, compact form). The SDK
# does not verify it: check it with a JOSE library against the public keys at
# https://api.poli.page/.well-known/jwks.json.
print(f"JWS: {result.jws[:40]}...")
