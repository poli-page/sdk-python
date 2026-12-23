import os

from poli_page import PoliPage

client = PoliPage(
    api_key=os.environ["POLI_PAGE_API_KEY"],
    timeout=30.0,
    max_retries=3,
    retry_delay=0.25,
    on_retry=lambda event: print(f"retry {event.attempt} in {event.delay_ms:.0f} ms"),
    on_error=lambda err: print(f"failed: {err.code}"),
)
