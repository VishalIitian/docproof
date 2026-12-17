import pytest

from invoicelens import guardrails
from invoicelens.checks import gstin_valid
from invoicelens.models import Invoice


def test_file_bytes_must_match_the_extension(tmp_path):
    fake = tmp_path / "invoice.pdf"
    fake.write_bytes(b"MZ\x90\x00 this is an executable")
    with pytest.raises(guardrails.InputRejected, match="not really a .pdf"):
        guardrails.check_file(fake)


def test_empty_and_oversized_files_are_rejected(tmp_path, monkeypatch):
    empty = tmp_path / "a.pdf"
    empty.write_bytes(b"")
    with pytest.raises(guardrails.InputRejected, match="empty"):
        guardrails.check_file(empty)
    monkeypatch.setattr(guardrails, "MAX_FILE_BYTES", 10)
    big = tmp_path / "b.pdf"
    big.write_bytes(b"%PDF-" + b"x" * 100)
    with pytest.raises(guardrails.InputRejected, match="limit"):
        guardrails.check_file(big)


def test_injection_patterns(injection_pdf, invoice_pdf):
    from invoicelens import ingest

    assert guardrails.scan_for_injection(ingest.load(injection_pdf))
    assert guardrails.scan_for_injection(ingest.load(invoice_pdf)) == []


def test_mask_pii():
    text = "GSTIN 29ABCDE1234F1Z5, PAN ABCDE1234F, mail a.b@example.com, call +91 9876543210"
    masked = guardrails.mask_pii(text)
    assert "ABCDE1234F" not in masked
    assert "29**********1Z5" in masked
    assert "[email]" in masked and "[phone]" in masked


def test_sanity_warnings():
    warnings = guardrails.sanity_warnings(Invoice(total=-5.0, invoice_date="1890-01-01"))
    assert any("negative" in w for w in warnings)
    assert any("implausible" in w for w in warnings)
    assert guardrails.sanity_warnings(Invoice(total=10.0, invoice_date="2026-03-01")) == []


def test_gstin_checksum():
    valid = "27AAPFU0939F1ZV"  # a widely published sample GSTIN with a correct check character
    assert gstin_valid(valid)
    assert not gstin_valid(valid[:-1] + "W")  # wrong check character
    assert not gstin_valid("29ABCDE1234F1Z")  # too short
    assert not gstin_valid("45AAPFU0939F1ZV")  # no such state code


def test_page_limit_is_checked_before_rendering(tmp_path, monkeypatch, invoice_pdf):
    from fakes import fake_llm

    from invoicelens import pipeline

    monkeypatch.setattr(guardrails, "MAX_PAGES", 0)
    with pytest.raises(guardrails.InputRejected, match="limit is 0"):
        pipeline.extract(invoice_pdf, llm=fake_llm())


def test_parallel_pdf_loads_do_not_crash(invoice_pdf):
    from concurrent.futures import ThreadPoolExecutor

    from invoicelens import ingest

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: ingest.load(invoice_pdf), range(16)))
    assert all(len(r) == 1 and r[0].words for r in results)
