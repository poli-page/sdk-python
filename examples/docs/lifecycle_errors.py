from poli_page import PoliPage, PoliPageError, error_codes

client = PoliPage()


def render_invoice() -> str:
    try:
        client.render.document(
            {"project": "billing", "template": "invoice", "data": {"invoiceNumber": "INV-001"}}
        )
    except PoliPageError as err:
        if err.code == error_codes.ORGANIZATION_PAYMENT_GRACE:
            return "Subscription has unpaid invoices."
        if err.code == error_codes.ORGANIZATION_CANCELLED:
            return "Subscription cancelled: the service is read-only."
        if err.code == error_codes.ORGANIZATION_PURGED:
            return "Organization has been purged."
        if err.code == error_codes.DOCUMENT_NOT_FOUND:
            return "404: no such document."
        if err.code == error_codes.DOCUMENT_GONE:
            return "410: deleted, or a sandbox document past 30 days."
        raise
    return "Invoice rendered."


print(render_invoice())
