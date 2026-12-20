"""A fake model that answers like the real one, so the whole system can be tested without a network or a key."""

from docproof.providers import FakeLLM

INVOICE = {
    "invoice_number": "INV-2041", "invoice_date": "2026-03-01", "seller_name": "Acme Traders",
    "seller_gstin": None, "buyer_name": None, "buyer_gstin": None, "currency": "INR",
    "line_items": [{"description": "Widget", "hsn_sac": None, "quantity": 2, "unit_price": 750.0, "amount": 1500.0}],
    "subtotal": 1500.0, "cgst": 37.5, "sgst": 37.5, "igst": None, "total": 1575.0,
}


def claims(*items, found=True) -> dict:
    """An answer in the model's format: claims(("text", "S1", "quote"), ("text", None, None), ...).
    A claim with no source is a note, or kind "computed" if its source is "COMPUTED"."""
    out = []
    for text, source, quote in items:
        if source == "COMPUTED":
            out.append({"text": text, "kind": "computed", "citations": []})
        elif source is None:
            out.append({"text": text, "kind": "note", "citations": []})
        else:
            out.append({"text": text, "kind": "fact", "citations": [{"source": source, "quote": quote}]})
    return {"found": found, "claims": out}


OVERVIEW = {"doc_type": "invoice", "title": "Invoice INV-2041 from Acme Traders",
            "summary": "A tax invoice from Acme Traders for two widgets.", "key_facts": []}


def fake_llm(invoice=None, plan=None, answer=None, overview=None, statement=None, fields=None) -> FakeLLM:
    def respond(name, parts):
        if name == "overview":
            return overview or OVERVIEW
        if name == "invoice":
            return invoice or INVOICE
        if name == "statement" and statement is not None:
            return statement
        if name == "fields" and fields is not None:
            return fields(parts) if callable(fields) else fields
        if name == "query_plan":
            return plan or {"intent": "search", "seller": None, "buyer": None, "date_from": None, "date_to": None,
                            "search_text": " ".join(p for p in parts if isinstance(p, str))}
        if name == "answer":
            return answer or claims(("Acme Traders billed INR 1,575.00.", "S1", "Grand Total Rs. 1,575.00"))
        raise AssertionError(name)

    return FakeLLM(respond=respond)


STATEMENT = {
    "bank_name": "Kaveri Co-operative Bank", "account_holder": "Meera Joshi", "account_number": "XXXXXX4321",
    "period_start": "2026-03-01", "period_end": "2026-03-31", "currency": "INR",
    "opening_balance": 10000.0, "closing_balance": 31000.0,
    "transactions": [
        {"date": "2026-03-02", "description": "Salary March", "debit": None, "credit": 50000.0, "balance": 60000.0},
        {"date": "2026-03-05", "description": "Rent transfer", "debit": 25000.0, "credit": None, "balance": 35000.0},
        {"date": "2026-03-12", "description": "Grocery store", "debit": 2500.0, "credit": None, "balance": 32500.0},
        {"date": "2026-03-20", "description": "Electricity bill", "debit": 1500.0, "credit": None,
         "balance": 31000.0},
    ],
}
STATEMENT_OVERVIEW = {"doc_type": "bank_statement", "title": "Kaveri Co-operative Bank statement, March 2026",
                      "summary": "Meera Joshi's account statement for March 2026.", "key_facts": []}

AGREEMENT_OVERVIEW = {
    "doc_type": "other", "title": "Rent agreement, Flat 302, Kothrud, Pune",
    "summary": "Ramesh Kulkarni rents Flat 302 in Kothrud, Pune to Priya Nair for eleven months.",
    "key_facts": [
        # real quote across two printed lines
        {"label": "Monthly rent", "value": "Rs. 25,000", "page": 1,
         "quote": "The monthly rent is Rs. 25,000 payable on or before the 5th of every month."},
        # real quote, typed with different punctuation and spacing
        {"label": "Security deposit", "value": "Rs. 1,50,000", "page": 1,
         "quote": "the tenant shall pay a security deposit of Rs 1,50,000"},
        # real quote, but the value isn't what it says
        {"label": "Notice period", "value": "three months", "page": 1,
         "quote": "Either party may end this agreement with two months notice."},
        # invented: nothing like it is on the page
        {"label": "Pets", "value": "not allowed", "page": 1, "quote": "No pets are allowed in the flat."},
    ],
}
