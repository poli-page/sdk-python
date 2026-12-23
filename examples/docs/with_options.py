from poli_page import PoliPage

client = PoliPage()

slow_client = client.with_options(timeout=120.0, max_retries=5)
pdf = slow_client.render.pdf(
    {"project": "billing", "template": "yearly-report", "data": {"year": 2026}}
)
