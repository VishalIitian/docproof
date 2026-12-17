"""A fake model that answers like the real one, so the whole system can be tested without a network or a key."""

from invoicelens.providers import FakeLLM

INVOICE = {
    "invoice_number": "INV-2041", "invoice_date": "2026-03-01", "seller_name": "Acme Traders",
    "seller_gstin": None, "buyer_name": None, "buyer_gstin": None, "currency": "INR",
    "line_items": [{"description": "Widget", "hsn_sac": None, "quantity": 2, "unit_price": 750.0, "amount": 1500.0}],
    "subtotal": 1500.0, "cgst": 37.5, "sgst": 37.5, "igst": None, "total": 1575.0,
}


def fake_llm(invoice=None, plan=None, answer=None) -> FakeLLM:
    def respond(name, parts):
        if name == "invoice":
            return invoice or INVOICE
        if name == "query_plan":
            return plan or {"intent": "search", "seller": None, "buyer": None, "date_from": None, "date_to": None,
                            "search_text": " ".join(p for p in parts if isinstance(p, str))}
        if name == "answer":
            return answer or {"answer": "Acme Traders billed INR 1,575.00 [S1].", "found": True, "cited": ["S1"]}
        raise AssertionError(name)

    return FakeLLM(respond=respond)
