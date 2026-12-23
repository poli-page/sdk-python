from poli_page import PoliPage, PoliPageError

client = PoliPage()

try:
    client.render.pdf({"project": "billing", "template": "invoice", "data": {}})
except PoliPageError as err:
    print(err.code, err.request_id, err.message)
