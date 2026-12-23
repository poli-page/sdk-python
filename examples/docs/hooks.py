import logging

from poli_page import PoliPage, PoliPageError, RetryEvent

log = logging.getLogger(__name__)


def on_retry(event: RetryEvent) -> None:
    log.warning(f"retry {event.attempt} after {event.delay_ms:.0f} ms: {event.reason.code}")


def on_error(err: PoliPageError) -> None:
    log.error(f"Poli Page call failed: {err.code}")


client = PoliPage(on_retry=on_retry, on_error=on_error)  # reads POLI_PAGE_API_KEY
