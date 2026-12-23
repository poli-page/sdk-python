from poli_page import AuthenticationError, PoliPage, PoliPageError, RateLimitError

client = PoliPage()

try:
    client.render.pdf(
        {"project": "billing", "template": "invoice", "data": {"invoiceNumber": "INV-001"}}
    )
except RateLimitError:
    print("Rate limited: queue the job for later.")
except AuthenticationError:
    print("Key refused: refresh your credentials.")
except PoliPageError as err:
    if err.is_retryable():
        print("The SDK already retried up to max_retries.")
    print(err.code, err.status, err.request_id)
