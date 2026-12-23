import logging

logging.basicConfig()  # a handler, so the records are printed
# Retries (when an `on_retry` hook is set) at INFO, terminal failures at ERROR:
logging.getLogger("poli_page").setLevel(logging.INFO)
