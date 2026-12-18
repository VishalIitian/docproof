import json

import pytest
from conftest import INVOICE_LINES, make_pdf
from fakes import INVOICE, fake_llm
from fastapi.testclient import TestClient

from invoicelens import corrections, service
from invoicelens.cli import main
from invoicelens.corrections import CorrectionError
from invoicelens.server import create_app
from invoicelens.store import Store


def add(store, tmp_path, name, **fields):
    path = tmp_path / f"{name}.pdf"
    path.write_bytes(make_pdf([*INVOICE_LINES, (72, 100, name)]))
    return service.process(path, store, fake_llm(invoice={**INVOICE, **fields}))


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


def test_fixing_a_misread_total(store, tmp_path):
    wrong = add(store, tmp_path, "a", total=1875.0)  # the model misread 1,575.00
    assert wrong.needs_review and wrong.confidence["total"] == "low" and "total" not in wrong.citations
    fixed = corrections.correct(store, wrong.document_id, {"total": "Rs. 1,575.00"}, fake_llm(), note="checked")
    assert fixed.invoice.total == 1575.0 and fixed.corrected == ["total"]
    assert all(c.passed for c in fixed.checks) and fixed.confidence["total"] == "high"
    assert fixed.citations["total"].text == "1,575.00"  # found on the page: it gets a box
    assert fixed.review_status == "pending"  # a changed invoice still needs a person's approval
    assert [(c["path"], c["old_value"], c["new_value"], c["note"]) for c in store.corrections(wrong.document_id)] == [
        ("total", 1875.0, 1575.0, "checked")]
    assert store.query_invoices()[0]["total"] == 1575.0  # the rows that answers and exports use
    summary = next(c for c in store.summary_chunks([wrong.document_id]))
    assert "1575.0" in summary.text and "1875" not in summary.text
    page_chunks = store.db.execute("SELECT COUNT(*) FROM chunks WHERE kind = 'page'").fetchone()[0]
    assert page_chunks > 0  # the page text was re-indexed, not lost


def test_values_are_checked(store, tmp_path):
    doc = add(store, tmp_path, "a").document_id
    for changes, message in [({"totl": "1"}, "unknown field"), ({"total": "abc"}, "total: "),
                             ({"invoice_date": "01/03/2026"}, "YYYY-MM-DD"),
                             ({"line_items[3].amount": "1"}, "unknown field"),
                             ({"line_items[0].amount": None}, "line_items[0].amount")]:
        with pytest.raises(CorrectionError, match=message.replace("[", r"\[").replace("]", r"\]")):
            corrections.correct(store, doc, changes)
    assert store.corrections() == []
    same = corrections.correct(store, doc, {"total": "1575", "seller_name": "Acme Traders"})
    assert same.corrected == [] and store.corrections() == []  # nothing actually changed: nothing recorded
    cleared = corrections.correct(store, doc, {"currency": "", "buyer_gstin": "27 aapfu0939f1zv"})
    assert cleared.invoice.currency is None and cleared.invoice.buyer_gstin == "27AAPFU0939F1ZV"
    assert corrections.parse_pairs(["total=1575", "buyer_name="]) == {"total": "1575", "buyer_name": None}


def test_status_after_a_correction(store, tmp_path):
    approved = add(store, tmp_path, "a")
    store.set_review(approved.document_id, "approved")
    again = corrections.correct(store, approved.document_id, {"invoice_number": "INV-2041A"})
    assert again.review_status == "pending"  # changed after approval: approve again
    rejected = add(store, tmp_path, "b", invoice_number="X-1")
    store.set_review(rejected.document_id, "rejected")
    assert corrections.correct(store, rejected.document_id, {"total": "1500"}).review_status == "rejected"


def test_a_correction_can_reveal_a_duplicate(store, tmp_path):
    first = add(store, tmp_path, "a")
    second = add(store, tmp_path, "b", invoice_number="INV-9999", total=1600.0)
    assert not second.duplicates
    fixed = corrections.correct(store, second.document_id, {"invoice_number": "INV-2041"})
    assert [d.document_id for d in fixed.duplicates] == [first.document_id]
    again = corrections.correct(store, first.document_id, {"buyer_name": "Zen"})
    assert not again.duplicates  # only earlier invoices count: the original isn't flagged as a copy of its copy


def test_documents_stored_before_words_were_kept(store, tmp_path):
    doc = add(store, tmp_path, "a", total=1875.0).document_id
    for f in (store.dir / "pages" / doc).glob("*.words.json"):
        f.unlink()
    fixed = corrections.correct(store, doc, {"total": "1575"})
    assert "total" not in fixed.citations and fixed.confidence["total"] == "high"  # verified by a person
    kinds = [r[0] for r in store.db.execute("SELECT kind FROM chunks WHERE doc_id = ?", (doc,))]
    assert kinds.count("summary") == 1 and "page" in kinds  # summary rebuilt, old page chunks kept


def test_feedback_summary_and_eval_labels(store, tmp_path):
    a = add(store, tmp_path, "a", total=1875.0).document_id
    corrections.correct(store, a, {"total": "1575"})
    store.set_review(a, "approved")
    b = add(store, tmp_path, "b", invoice_number="INV-2050").document_id
    store.set_review(b, "approved")
    add(store, tmp_path, "c", invoice_number="INV-2060")  # never reviewed: not counted, not exported
    s = corrections.summary(store)
    assert s["corrections"] == 1 and s["by_field"] == {"total": 1} and s["approved_invoices"] == 2
    assert s["approved_fields_corrected"] == 1 and 0.9 < s["field_accuracy_on_approved"] < 1
    written, skipped = corrections.export_labels(store, tmp_path / "real")
    assert (written, skipped) == (2, [])
    label = json.loads((tmp_path / "real" / "labels" / f"{a}.json").read_text())
    assert label["total"] == 1575.0 and label["_meta"]["corrected"] == ["total"]
    assert (tmp_path / "real" / "docs" / f"{a}.pdf").read_bytes().startswith(b"%PDF")


def test_api(store, tmp_path):
    doc = add(store, tmp_path, "a", total=1875.0).document_id
    client = TestClient(create_app(store=store, llm_factory=fake_llm))
    r = client.patch(f"/api/documents/{doc}", json={"changes": {"total": 1575}, "note": "from the PDF"})
    assert r.status_code == 200 and r.json()["corrected"] == ["total"] and r.json()["review_status"] == "pending"
    assert client.patch(f"/api/documents/{doc}", json={"changes": {"nope": 1}}).status_code == 422
    assert client.patch("/api/documents/abcdefabcdef", json={"changes": {"total": 1}}).status_code == 404
    assert client.get(f"/api/documents/{doc}/corrections").json()[0]["new_value"] == 1575.0
    assert client.get("/api/corrections").json()["corrections"] == 1
    assert client.get("/api/stats").json()["corrections"] == 1


def test_cli(store, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("INVOICELENS_DATA_DIR", str(store.dir))
    monkeypatch.delenv("FASTROUTER_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    doc = add(store, tmp_path, "a", total=1875.0).document_id
    assert main(["correct", doc, "total=1,575", "--note", "typo"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["corrected"] == ["total"] and out["history"][0]["old_value"] == 1875.0
    assert main(["approve", doc]) == 0 and Store(store.dir).get(doc).review_status == "approved"
    assert main(["corrections", "--export-labels", str(tmp_path / "real")]) == 0
    assert "wrote 1 labeled invoices" in capsys.readouterr().err
    assert main(["correct", doc, "total"]) == 1  # not PATH=VALUE
