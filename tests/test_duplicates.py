from conftest import INVOICE_LINES, make_pdf
from fakes import INVOICE, fake_llm

from invoicelens import duplicates, service
from invoicelens.models import Invoice
from invoicelens.store import Store


def add(store, tmp_path, name, **fields):
    """A different file each time (so the SHA-256 check doesn't catch it), extracted as `fields`."""
    path = tmp_path / f"{name}.pdf"
    path.write_bytes(make_pdf([*INVOICE_LINES, (72, 100, name)]))
    return service.process(path, store, fake_llm(invoice={**INVOICE, **fields}))


def test_same_number_from_same_seller_is_flagged(tmp_path):
    store = Store(tmp_path / "data")
    first = add(store, tmp_path, "scan")
    copy = add(store, tmp_path, "photo", invoice_number="inv 2041", seller_name="ACME TRADERS PVT. LTD.")
    assert not first.duplicates and not first.needs_review
    assert [(d.document_id, d.reason) for d in copy.duplicates] == [
        (first.document_id, "same seller and invoice number")]
    assert copy.needs_review and copy.review_reasons[0].startswith(f"possible duplicate of {first.document_id}")
    assert store.get(copy.document_id).review_status == "pending"


def test_same_date_and_total_with_a_different_number_is_flagged(tmp_path):
    store = Store(tmp_path / "data")
    add(store, tmp_path, "a")
    copy = add(store, tmp_path, "b", invoice_number="INV-2O41")  # O for 0: a misread number
    assert [d.reason for d in copy.duplicates] == ["same seller, date and total"]


def test_not_duplicates(tmp_path):
    store = Store(tmp_path / "data")
    add(store, tmp_path, "a")
    assert not add(store, tmp_path, "b", seller_name="Acme Electricals").duplicates  # same number, other seller
    assert not add(store, tmp_path, "c", invoice_number="INV-2042", total=1600.0).duplicates  # next bill
    assert not add(store, tmp_path, "d", invoice_number="INV-2043", invoice_date="2026-03-02").duplicates


def test_rejected_invoices_and_the_same_file_twice(tmp_path):
    store = Store(tmp_path / "data")
    first = add(store, tmp_path, "a")
    store.set_review(first.document_id, "rejected")
    assert not add(store, tmp_path, "b").duplicates  # the earlier one was rejected: not a double payment
    path = tmp_path / "b.pdf"
    again = service.process(path, store, fake_llm())  # identical file: the stored result, no second entry
    assert len(store.list_documents()) == 2 and not again.duplicates


def test_gstin_matches_even_when_names_differ():
    row = {"seller_gstin": "27AAPFU0939F1ZV", "seller_name": "Acme"}
    assert duplicates.same_seller(Invoice(seller_gstin="27aapfu0939f1zv", seller_name="Zenith"), row)
    assert duplicates.same_seller(Invoice(seller_name="Acme Pvt Ltd"), row)
    assert not duplicates.same_seller(Invoice(seller_name="Acme Traders"), row)
    assert duplicates.norm_number("INV/26-27/0386") == duplicates.norm_number("inv-26 27-0386")
