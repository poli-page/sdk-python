from poli_page import PoliPage

client = PoliPage()

pdf = client.render.pdf(
    {"project": "billing", "template": "invoice", "data": {}, "timeout": 5.0}
)
