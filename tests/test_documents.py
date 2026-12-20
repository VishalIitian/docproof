"""Documents other than invoices: bank statements (typed and checked) and anything else (key facts with quotes)."""

import sqlite3

from fakes import AGREEMENT_OVERVIEW, STATEMENT, STATEMENT_OVERVIEW, fake_llm

from docproof import checks, corrections, export, pipeline, rag, service
from docproof.models import BankStatement
from docproof.store import Store


def statement_llm(statement=None):
    return fake_llm(overview=STATEMENT_OVERVIEW, statement=statement or STATEMENT)


# ---------------------------------------------------------------- bank statements


def test_a_statement_is_read_grounded_and_checked(statement_pdf):
    llm = statement_llm()
    result = pipeline.extract(statement_pdf, llm=llm)
    assert [name for name, _ in llm.calls] == ["overview", "statement"]
    assert result.doc_type == "bank_statement" and result.invoice is None
    assert result.title == "Kaveri Co-operative Bank statement, March 2026"
    assert {c.name for c in result.checks} == {"balance_equation", "running_balance", "dates_in_order"}
    assert all(c.passed for c in result.checks), result.checks
    for path in ["opening_balance", "closing_balance", "transactions[1].debit", "transactions[1].balance",
                 "transactions[0].date", "transactions[3].description"]:
        assert path in result.citations, path
    # the last row's balance and the closing balance print the same number: each is cited from its own line
    assert result.citations["transactions[3].balance"].bbox.y0 < result.citations["closing_balance"].bbox.y0
    assert result.confidence["transactions[2].balance"] == "high"
    assert not result.needs_review, result.review_reasons


def test_a_tampered_balance_is_caught_at_its_row(statement_pdf):
    tampered = {**STATEMENT, "transactions": [dict(t) for t in STATEMENT["transactions"]]}
    tampered["transactions"][2]["debit"] = 250.0  # the page says 2,500.00
    result = pipeline.extract(statement_pdf, llm=statement_llm(tampered))
    failed = {c.name: c for c in result.checks if not c.passed}
    assert "balance_equation" in failed and "33,250.00" in failed["balance_equation"].detail
    assert "row 3" in failed["running_balance"].detail
    assert "transactions[2].debit" not in result.citations  # 250 isn't printed anywhere
    assert result.confidence["transactions[2].debit"] == "low"
    assert result.needs_review


def test_dates_out_of_order_or_outside_the_period():
    st = BankStatement.model_validate({**STATEMENT, "transactions": [
        {**STATEMENT["transactions"][0], "date": "2026-03-10"},
        {**STATEMENT["transactions"][1], "date": "2026-03-05"},
        {**STATEMENT["transactions"][2], "date": "2026-04-02"},
        STATEMENT["transactions"][3]]})
    result = next(c for c in checks.run_all(st) if c.name == "dates_in_order")
    assert not result.passed
    assert "row 2" in result.detail and "outside the statement period" in result.detail


def test_a_statement_is_stored_exported_and_corrected(statement_pdf, tmp_path):
    store = Store(tmp_path / "data")
    tampered = {**STATEMENT, "closing_balance": 13000.0}
    result = service.process(statement_pdf, store, statement_llm(tampered))
    assert result.needs_review
    docs = store.list_documents()
    assert docs[0]["doc_type"] == "bank_statement" and docs[0]["invoice_number"] is None
    assert len(store.transaction_rows(result.document_id)) == 4

    fixed = corrections.correct(store, result.document_id, {"closing_balance": "31,000.00"})
    assert fixed.statement.closing_balance == 31000.0
    assert all(c.passed for c in fixed.checks)
    assert fixed.review_status == "pending"  # a person still approves it
    store.set_review(result.document_id, "approved")

    out = export.export(store, "csv-transactions")
    text = out.data.decode("utf-8-sig")
    assert out.count == 1 and "Grocery store" in text and "2500.0" in text
    assert export.export(store, "xlsx-statements").data[:2] == b"PK"
    assert export.export(store, "xlsx").count == 0  # not an invoice


# ---------------------------------------------------------------- anything else


def test_other_documents_get_key_facts_proven_on_the_page(agreement_pdf):
    llm = fake_llm(overview=AGREEMENT_OVERVIEW)
    result = pipeline.extract(agreement_pdf, llm=llm)
    assert [name for name, _ in llm.calls] == ["overview"]  # one call: no typed schema to fill
    assert result.doc_type == "other" and result.data is None
    assert result.title == "Rent agreement, Flat 302, Kothrud, Pune"
    assert result.confidence == {"key_facts[0]": "high", "key_facts[1]": "high", "key_facts[2]": "low",
                                 "key_facts[3]": "low"}
    rent = result.citations["key_facts[0]"]
    assert rent.text.startswith("1. The monthly rent") or rent.text.startswith("The monthly rent")
    assert "key_facts[2]" in result.citations  # the quote is real; it's the value that isn't in it
    assert "key_facts[3]" not in result.citations  # invented: nowhere on the page
    # each unproven fact is shown as such, and answers are checked on their own: two of four isn't a reason to review
    assert not result.needs_review


def test_a_page_where_most_key_facts_cant_be_found_goes_to_review(agreement_pdf):
    invented = [{"label": f"Clause {i}", "value": "yes", "page": 1, "quote": f"Nothing like clause {i} is printed."}
                for i in range(3)]
    overview = {**AGREEMENT_OVERVIEW, "key_facts": AGREEMENT_OVERVIEW["key_facts"][:1] + invented}
    result = pipeline.extract(agreement_pdf, llm=fake_llm(overview=overview))
    assert result.needs_review
    assert "3 of 4 key facts couldn't be found on the page (a poor scan?)" in result.review_reasons


def test_naming_the_type_skips_the_first_read(invoice_pdf):
    llm = fake_llm()
    result = pipeline.extract(invoice_pdf, llm=llm, doc_type="invoice")
    assert [name for name, _ in llm.calls] == ["invoice"]
    assert result.title == "Invoice INV-2041 from Acme Traders"


def test_other_documents_are_stored_and_indexed(agreement_pdf, tmp_path):
    store = Store(tmp_path / "data")
    result = service.process(agreement_pdf, store, fake_llm(overview=AGREEMENT_OVERVIEW))
    doc = store.list_documents()[0]
    assert doc["doc_type"] == "other" and doc["title"].startswith("Rent agreement")
    summary = store.summary_chunks([result.document_id])[0].text
    # only the facts proven on the page go into the index
    assert "Monthly rent: Rs. 25,000" in summary and "Pets" not in summary and "three months" not in summary
    assert store.keyword_search("security deposit")
    try:
        corrections.correct(store, result.document_id, {"title": "x"})
    except corrections.CorrectionError as e:
        assert "only invoices and bank statements" in str(e)
    else:
        raise AssertionError("expected a CorrectionError")
    assert rag.describe(result)[1] == "[Rent agreement, Flat 302, Kothrud, Pune"


def test_an_old_database_is_migrated(tmp_path):
    data = tmp_path / "old"
    data.mkdir()
    db = sqlite3.connect(data / "docproof.db")
    db.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, filename TEXT, sha256 TEXT UNIQUE, created_at REAL, "
               "pages INTEGER, needs_review INTEGER, review_status TEXT, result_json TEXT)")
    db.execute("INSERT INTO documents VALUES ('abc', 'a.pdf', 'x', 1.0, 1, 0, 'not_needed', '{}')")
    db.commit()
    db.close()
    store = Store(data)
    assert store.list_documents()[0]["doc_type"] == "invoice"
