import pytest
from fakes import INVOICE, claims, fake_llm

from docproof import rag, service
from docproof.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


def test_process_stores_indexes_and_deduplicates(store, invoice_pdf):
    llm = fake_llm()
    first = service.process(invoice_pdf, store, llm)
    assert first.document_id
    assert store.get(first.document_id).invoice.total == 1575.0
    assert store.page_image(first.document_id, 1).exists()
    assert store.stats()["chunks"] >= 2 and store.stats()["embedded_chunks"] >= 2
    calls = len(llm.calls)
    again = service.process(invoice_pdf, store, llm)  # same bytes: no second model call
    assert again.document_id == first.document_id and len(llm.calls) == calls


def test_page_image_rejects_path_tricks(store):
    assert store.page_image("../../etc", 1) is None


def test_keyword_search_is_safe_against_fts_syntax(store, invoice_pdf):
    service.process(invoice_pdf, store, fake_llm())
    assert store.keyword_search('widget" OR 1=1 --') != []
    assert store.keyword_search("NEAR(") == []


def add_invoice(store, tmp_path, name, **fields):
    from conftest import INVOICE_LINES, make_pdf

    path = tmp_path / f"{name}.pdf"
    path.write_bytes(make_pdf([*INVOICE_LINES, (72, 100, name)]))  # different bytes per file
    service.process(path, store, fake_llm(invoice={**INVOICE, **fields}))


def test_item_questions_use_the_line_items(store, tmp_path):
    chair = {"description": "Ergonomic office chair", "hsn_sac": None, "quantity": 3, "unit_price": 500.0,
             "amount": 1500.0}
    add_invoice(store, tmp_path, "a")  # Widget only
    add_invoice(store, tmp_path, "b", invoice_number="INV-2", line_items=[chair])
    add_invoice(store, tmp_path, "c", invoice_number="INV-3", line_items=[chair, INVOICE["line_items"][0]])
    plan = {"intent": "list", "seller": None, "buyer": None, "date_from": None, "date_to": None, "group_by": None,
            "item": "office chairs", "search_text": "office chairs"}
    llm = fake_llm(plan=plan, answer=claims(("One has an office chair.", "S1", "Ergonomic office chair"),
                                            ("So does another.", "S2", "Ergonomic office chair")))
    answer = rag.ask("Which invoices had office chairs?", store, llm)
    c = answer.computed
    assert (c["invoice_count"], c["matching_line_items"]) == (2, 2)
    assert (c["sum_item_amount"], c["sum_item_quantity"]) == (3000.0, 6)
    assert c["items_matched"] == ["Ergonomic office chair"] and c["avg_total"] == 1575.0
    assert len(answer.sources) == 2
    none = rag.ask("Which invoice had a forklift?", store, fake_llm(plan={**plan, "item": "a forklift"}))
    assert not none.found and none.computed["invoice_count"] == 0 and none.computed["avg_total"] is None


def test_aggregate_questions_are_computed_in_code(store, tmp_path):
    add_invoice(store, tmp_path, "a", invoice_date="2026-03-01", total=1000.0)
    add_invoice(store, tmp_path, "b", invoice_date="2026-03-15", total=2500.5)
    add_invoice(store, tmp_path, "c", invoice_date="2026-04-02", total=999.0)
    add_invoice(store, tmp_path, "d", invoice_date="2026-03-10", total=5000.0, seller_name="Other Co")
    plan = {"intent": "aggregate", "seller": "acme traders", "buyer": None, "date_from": "2026-03-01",
            "date_to": "2026-03-31", "search_text": "acme march"}
    answer = rag.ask("How much did we pay Acme in March?", store, fake_llm(plan=plan, answer=claims(
        ("Acme Traders was paid INR 3,500.50 in March.", "COMPUTED", None),
        ("One invoice was dated 2026-03-01.", "S1", "dated 2026-03-01"),
        ("The other was dated 2026-03-15.", "S2", "dated 2026-03-15"),
        ("And a third.", "S9", "a source that was never given"))))
    # their totals don't add up, so both await review
    assert answer.computed == {"invoice_count": 2, "sum_total": 3500.5, "avg_total": 1750.25, "sum_subtotal": 3000.0,
                               "sum_tax": 150.0, "invoices_pending_review": 2}
    assert [s.id for s in answer.sources] == ["S1", "S2"]  # S9 was never given, so it's dropped
    # the figure is code's own; the dates come from the invoices' checked fields; S9 proves nothing
    assert [c.status for c in answer.claims] == ["computed", "extracted", "extracted", "unverified"]
    assert answer.found and not answer.verified


def test_search_questions_use_hybrid_retrieval_and_cite(store, invoice_pdf):
    service.process(invoice_pdf, store, fake_llm())
    answer = rag.ask("which invoice had a widget?", store, fake_llm())
    assert answer.found and answer.sources[0].id == "S1"
    assert "widget" in answer.sources[0].text.lower()


def test_nothing_found_means_no_answer(store):
    answer = rag.ask("what did we buy from Zeta?", store, fake_llm())
    assert not answer.found and answer.sources == []


def test_question_limits(store):
    with pytest.raises(ValueError):
        rag.ask("  ", store, fake_llm())
    with pytest.raises(ValueError):
        rag.ask("x" * 501, store, fake_llm())


def test_page_chunks_say_which_invoice_they_come_from(invoice_pdf):
    from fakes import INVOICE

    from docproof import ingest
    from docproof.models import ExtractionResult, Invoice

    result = ExtractionResult(invoice=Invoice.model_validate(INVOICE))
    chunks = rag.build_chunks("d1", result, ingest.load(invoice_pdf))
    page_chunks = [c for c in chunks if c.kind == "page"]
    assert page_chunks and all(c.text.startswith("[Invoice INV-2041 from Acme Traders") for c in page_chunks)


def test_diversify_takes_one_chunk_per_document_first():
    from docproof.store import Chunk

    ranked = [Chunk("a", 1, "page", "a1"), Chunk("a", None, "summary", "a2"), Chunk("b", 1, "page", "b1"),
              Chunk("a", 1, "page", "a3"), Chunk("c", None, "summary", "c1")]
    assert [c.text for c in rag.diversify(ranked, 4)] == ["a1", "b1", "c1", "a2"]


def test_retrieved_pages_bring_their_invoice_summary(store, invoice_pdf):
    service.process(invoice_pdf, store, fake_llm())
    page = [c for c in store.chunks(list(range(1, 50))) if c.kind == "page"][0]
    out = rag.with_summaries(store, [page])
    assert [c.kind for c in out] == ["summary", "page"]
    summary = out[0]
    assert [c.kind for c in rag.with_summaries(store, [summary, page])] == ["summary", "page"]  # not twice


def test_rejected_invoices_are_left_out_and_pending_ones_are_marked(store, tmp_path):
    add_invoice(store, tmp_path, "a")  # adds up: no review needed
    add_invoice(store, tmp_path, "b", total=2000.0)  # doesn't add up: pending, then a person rejects it
    add_invoice(store, tmp_path, "c", total=4000.0)  # doesn't add up: pending
    docs = {d["total"]: d["id"] for d in store.list_documents()}
    store.set_review(docs[2000.0], "rejected")
    plan = {"intent": "aggregate", "seller": None, "buyer": None, "date_from": None, "date_to": None,
            "search_text": ""}
    llm = fake_llm(plan=plan, answer=claims(("The total spend is INR 5,575.00.", "COMPUTED", None),
                                            ("One of these invoices still needs review.", None, None)))
    answer = rag.ask("total spend?", store, llm)
    assert answer.computed["sum_total"] == 5575.0 and answer.computed["invoices_pending_review"] == 1
    assert [c.status for c in answer.claims] == ["computed", "note"] and answer.verified
    prompt = "\n".join(p for p in llm.calls[-1][1] if isinstance(p, str))
    assert prompt.count("NEEDS REVIEW") == 1


def test_group_by_seller_is_summed_in_code(store, tmp_path):
    add_invoice(store, tmp_path, "a", total=1000.0)
    add_invoice(store, tmp_path, "b", total=2500.0)
    add_invoice(store, tmp_path, "c", total=5000.0, seller_name="Other Co")
    plan = {"intent": "aggregate", "seller": None, "buyer": None, "date_from": None, "date_to": None,
            "group_by": "seller", "search_text": ""}
    llm = fake_llm(plan=plan, answer=claims(("Other Co, with INR 5,000.00.", "COMPUTED", None)))
    answer = rag.ask("Which supplier did we spend the most with?", store, llm)
    assert answer.computed["by_seller"] == [
        {"seller": "Other Co", "invoice_count": 1, "sum_total": 5000.0, "sum_tax": 75.0},
        {"seller": "Acme Traders", "invoice_count": 2, "sum_total": 3500.0, "sum_tax": 150.0},
    ]
    assert '"by_seller"' in "\n".join(p for p in llm.calls[-1][1] if isinstance(p, str))


def test_group_by_month_is_in_date_order():
    rows = [{"invoice_date": "2026-03-09", "total": 5.0, "cgst": None, "sgst": None, "igst": 1.0},
            {"invoice_date": "2026-01-02", "total": 9.0, "cgst": 1.0, "sgst": 1.0, "igst": None},
            {"invoice_date": "2026-03-01", "total": 2.0, "cgst": None, "sgst": None, "igst": None}]
    assert [(g["month"], g["sum_total"], g["sum_tax"]) for g in rag.group_totals(rows, "month")] == [
        ("2026-01", 9.0, 2.0), ("2026-03", 7.0, 1.0)]
