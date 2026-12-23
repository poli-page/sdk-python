from poli_page import PoliPage
from poli_page.fs import render_to_file

client = PoliPage()  # reads POLI_PAGE_API_KEY
render_to_file(
    client,
    {
        "project": "getting-started",
        "template": "welcome",
        "data": {"name": "SDK Demo"},
    },
    "./welcome.pdf",
)
