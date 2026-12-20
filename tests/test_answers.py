"""Answers where every sentence is checked against the page."""

import pytest
from fakes import AGREEMENT_OVERVIEW, claims, fake_llm

from docproof import rag, service
from docproof.models import BankStatement
from docproof.store import Store


@pytest.fixture
def agreement(tmp_path, agreement_pdf):
    store = Store(tmp_path / "data")
    doc = service.process(agreement_pdf, store, fake_llm(overview=AGREEMENT_OVERVIEW))
    return store, doc.document_id


def test_each_claim_is_checked_against_the_page(agreement):
    store, doc_id = agreement
    llm = fake_llm(answer=claims(
        ("The monthly rent is Rs. 25,000.", "S2", "The monthly rent is Rs. 25,000 payable on or before"),
        ("It is due by the 5th of every month.", "S2", "payable on or before the 5th of every month"),
        ("The deposit is Rs. 2,00,000.", "S2", "a security deposit of Rs. 1,50,000"),
        ("Pets are not allowed.", "S2", "No pets are allowed in the flat."),
        ("The agreement doesn't mention maintenance charges.", None, None)))
    answer = rag.ask("What are the money terms?", store, llm, doc_ids=[doc_id])
    # asked about one short document: no query plan, the whole document is read
    assert [name for name, _ in llm.calls[-1:]] == ["answer"] and not any(n == "query_plan" for n, _ in llm.calls)
    assert [s.kind for s in rag.scoped_chunks(store, llm, "x", [doc_id])] == ["summary", "page"]

    rent, due, deposit, pets, note = answer.claims
    assert rent.status == "verified" and len(rent.evidence[0].boxes) == 1 and rent.evidence[0].page == 1
    assert due.status == "verified" and len(due.evidence[0].boxes) == 2  # the quote runs over two printed lines
    assert deposit.status == "unverified" and deposit.problems == ["2,00,000 is not in its quotes"]
    assert pets.status == "unverified" and pets.problems[0].startswith("quote not found in S2")
    assert note.status == "note"
    assert answer.found and not answer.verified
    assert "Pets" in answer.answer

    strict = rag.ask("What are the money terms?", store, llm, doc_ids=[doc_id], drop_unverified=True)
    assert "Pets" not in strict.answer and "2,00,000" not in strict.answer and "Rs. 25,000" in strict.answer
    assert len(strict.claims) == 5  # still reported, just not in the text


def test_a_fully_proven_answer_is_verified(agreement):
    store, doc_id = agreement
    llm = fake_llm(answer=claims(("Either party can end it with two months notice.", "S2",
                                  "Either party may end this agreement with two months notice.")))
    answer = rag.ask("How much notice is needed?", store, llm, doc_ids=[doc_id])
    assert answer.verified and answer.claims[0].status == "verified"
    assert [s.id for s in answer.sources] == ["S2"]


def test_quoting_a_model_written_summary_is_not_proof(agreement):
    store, doc_id = agreement
    # S1 is the summary chunk: for an agreement, those are the model's words, not the page's
    llm = fake_llm(answer=claims(("It is for eleven months.", "S1", "for eleven months")))
    answer = rag.ask("How long is it for?", store, llm, doc_ids=[doc_id])
    assert answer.claims[0].status in ("weak", "unverified") and not answer.verified


def test_not_found_and_unknown_documents(agreement):
    store, doc_id = agreement
    llm = fake_llm(answer=claims(("The agreement doesn't say who pays for repairs.", None, None), found=False))
    answer = rag.ask("Who pays for repairs?", store, llm, doc_ids=[doc_id])
    assert not answer.found and not answer.verified and answer.sources == []
    with pytest.raises(ValueError):
        rag.ask("anything", store, llm, doc_ids=["000000000000"])


def test_searching_all_documents_finds_an_agreement_clause(agreement, invoice_pdf):
    store, doc_id = agreement
    service.process(invoice_pdf, store, fake_llm())
    plan = {"intent": "search", "seller": None, "buyer": None, "date_from": None, "date_to": None, "group_by": None,
            "item": None, "search_text": "security deposit"}
    llm = fake_llm(plan=plan, answer=claims(("The deposit is Rs. 1,50,000.", "S2",
                                             "pay a security deposit of Rs. 1,50,000")))
    answer = rag.ask("How big is the security deposit?", store, llm)
    assert answer.sources[0].document_id == doc_id
    assert answer.verified, answer.claims


def test_bank_transaction_questions_are_computed_in_code(tmp_path, statement_pdf):
    from fakes import STATEMENT, STATEMENT_OVERVIEW

    store = Store(tmp_path / "data")
    service.process(statement_pdf, store, fake_llm(overview=STATEMENT_OVERVIEW, statement=STATEMENT))
    plan = {"intent": "aggregate", "data": "bank_transactions", "seller": None, "buyer": None,
            "date_from": "2026-03-01", "date_to": "2026-03-31", "group_by": None, "item": None,
            "search_text": "spend march"}
    llm = fake_llm(plan=plan, answer=claims(
        ("In March, INR 29,000.00 went out over 3 payments.", "COMPUTED", None),
        ("The largest was the rent transfer of 25,000.00.", "S2", "Rent transfer 25,000.00 35,000.00")))
    answer = rag.ask("How much did I spend in March, and what was the biggest payment?", store, llm)
    c = answer.computed
    assert (c["debit_count"], c["sum_debits"], c["sum_credits"]) == (3, 29000.0, 50000.0)
    assert c["largest_debit"] == {"date": "2026-03-05", "description": "Rent transfer", "amount": 25000.0}
    assert [cl.status for cl in answer.claims] == ["computed", "verified"] and answer.verified
    prompt = "\n".join(p for p in llm.calls[-1][1] if isinstance(p, str))
    assert "COMPUTED over the matching bank transactions" in prompt

    grocery = rag.ask("What did I spend on groceries?", store,
                      fake_llm(plan={**plan, "item": "grocery"}, answer=claims(("x", None, None))))
    assert grocery.computed["sum_debits"] == 2500.0
    assert grocery.computed["matching_transactions"][0]["description"] == "Grocery store"


def test_totals_over_a_chosen_statement_are_computed_from_its_rows_only(tmp_path, statement_pdf, invoice_pdf):
    from fakes import STATEMENT, STATEMENT_OVERVIEW

    store = Store(tmp_path / "data")
    march = service.process(statement_pdf, store, fake_llm(overview=STATEMENT_OVERVIEW, statement=STATEMENT))
    april = BankStatement.model_validate({**STATEMENT, "transactions": STATEMENT["transactions"][:2]})
    store.save(march.model_copy(update={"statement": april}), [], "april.pdf", "f" * 64)  # another statement
    invoice = service.process(invoice_pdf, store, fake_llm())
    # the plan says "invoices", but the chosen document is a statement: its rows are what gets added up
    plan = {"intent": "aggregate", "data": "invoices", "seller": None, "buyer": None, "date_from": None,
            "date_to": None, "group_by": None, "item": None, "search_text": "spent"}
    llm = fake_llm(plan=plan, answer=claims(("INR 29,000.00 went out.", "COMPUTED", None)))
    answer = rag.ask("How much was spent in May 2026?", store, llm, doc_ids=[march.document_id])
    assert answer.computed["sum_debits"] == 29000.0 and answer.computed["statements"] == 1
    assert answer.claims[0].status == "computed"

    # an agreement-like question about a statement: nothing to add up, so its text is read
    search = {**plan, "intent": "search"}
    llm = fake_llm(plan=search, answer=claims(("The bank is Kaveri Co-operative Bank.", "S1", "Kaveri Co-operative "
                                                                                              "Bank")))
    answer = rag.ask("Which bank is it?", store, llm, doc_ids=[march.document_id])
    assert answer.computed is None and {s.document_id for s in answer.sources} == {march.document_id}
    # chosen invoices are added up as invoices, and only the chosen ones
    llm = fake_llm(plan={**plan, "data": "bank_transactions"}, answer=claims(("x", None, None)))
    answer = rag.ask("Total billed in 2026?", store, llm, doc_ids=[invoice.document_id])
    assert answer.computed["invoice_count"] == 1


def test_a_year_named_in_the_question_may_be_repeated_but_other_numbers_may_not(agreement):
    store, doc_id = agreement
    llm = fake_llm(answer=claims(
        ("In 2026 the monthly rent is Rs. 25,000.", "S2", "The monthly rent is Rs. 25,000"),
        ("In 2027 the monthly rent is Rs. 25,000.", "S2", "The monthly rent is Rs. 25,000"),
        ("The rent is Rs. 30,000.", "S2", "The monthly rent is Rs. 25,000")))
    answer = rag.ask("Is the rent Rs. 30,000 in 2026?", store, llm, doc_ids=[doc_id])
    assert [c.status for c in answer.claims] == ["verified", "unverified", "unverified"]
    assert answer.claims[2].problems == ["30,000 is not in its quotes"]


def test_a_found_summary_of_an_agreement_brings_its_page_text(agreement):
    store, doc_id = agreement
    summary = store.summary_chunks([doc_id])
    chunks = rag.with_pages(store, summary, {doc_id: "other"})
    assert [c.kind for c in chunks] == ["summary", "page"]  # the summary isn't proof: the page is there to quote
    assert rag.with_pages(store, summary, {doc_id: "invoice"}) == summary  # an invoice's summary is its checked fields
    assert rag.with_pages(store, summary, {doc_id: "other"}, limit=10) == summary  # too long to bring whole


def test_a_year_may_come_from_the_quoted_page_but_nothing_else_may(tmp_path, statement_pdf):
    from fakes import STATEMENT, STATEMENT_OVERVIEW

    store = Store(tmp_path / "data")
    doc = service.process(statement_pdf, store, fake_llm(overview=STATEMENT_OVERVIEW, statement=STATEMENT))
    plan = {"intent": "search", "data": "bank_transactions", "seller": None, "buyer": None, "date_from": None,
            "date_to": None, "group_by": None, "item": None, "search_text": "closing balance"}
    llm = fake_llm(plan=plan, answer=claims(
        ("The closing balance for March 2026 was 31,000.00.", "S2", "Closing Balance 31,000.00"),
        ("The closing balance for March 2031 was 31,000.00.", "S2", "Closing Balance 31,000.00"),
        ("The closing balance on 30 March was 31,000.00.", "S2", "Closing Balance 31,000.00")))
    answer = rag.ask("What was the closing balance?", store, llm, doc_ids=[doc.document_id])
    # 2026 is printed on that page (the period); 2031 isn't; a day of the month is no year and must be quoted
    assert [c.status for c in answer.claims] == ["verified", "unverified", "unverified"]
