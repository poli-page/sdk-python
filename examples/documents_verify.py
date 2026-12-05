# Demonstrates: documents.verify_file / verify_bytes / verify - is this PDF one of ours?
from poli_page import PoliPage

client = PoliPage()

# Hashes the file locally with SHA-256 and asks the API who has this hash.
# The file itself is never uploaded.
result = client.documents.verify_file("invoice.pdf")

if not result.matches:
    print("No Poli Page document has this hash.")
for match in result.matches:
    print(
        f"{match.document_id}: {match.template_slug or 'unknown template'} "
        f"({match.state}, rendered {match.created_at})"
    )

# The same check for bytes you already hold, or for a hash you already have.
with open("invoice.pdf", "rb") as pdf_file:
    client.documents.verify_bytes(pdf_file.read())
client.documents.verify("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
