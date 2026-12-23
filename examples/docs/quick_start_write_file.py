from pathlib import Path
from poli_page import PoliPage

client = PoliPage()  # picks up POLI_PAGE_API_KEY from the environment

pdf = client.render.pdf({
    "project": "getting-started",
    "template": "welcome",
    "data": {"name": "SDK Demo"},
})

Path("./welcome.pdf").write_bytes(pdf)
