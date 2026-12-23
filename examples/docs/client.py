import os

from poli_page import PoliPage

# Explicit:
client = PoliPage(api_key=os.environ["POLI_PAGE_API_KEY"])

# Implicit — same env var, fewer characters:
client = PoliPage()
