import logging
import os

import httpx

from poli_page import PoliPage

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

client = PoliPage(
    api_key=os.environ["POLI_PAGE_API_KEY"],
    http_client=httpx.Client(
        event_hooks={
            "request": [lambda req: log.info("%s %s", req.method, req.url.path)],
            "response": [lambda res: log.info("HTTP %s", res.status_code)],
        }
    ),
)
pdf = client.render.pdf({"project": "billing", "template": "invoice", "data": {}})
