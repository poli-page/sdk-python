# Demonstrates: client.auth.whoami() - who is this API key?
from poli_page import PoliPage

client = PoliPage()

identity = client.auth.whoami()

print(f"{identity.key.name} ({identity.key.preview}) of {identity.org.name}")
print(f"environment: {identity.auth.environment}, key type: {identity.auth.key_type}")
