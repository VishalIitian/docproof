"""Custom fields on any document: typed, quoted, and checked on the page."""

import pytest
from fakes import AGREEMENT_OVERVIEW, fake_llm
from pydantic import ValidationError

from docproof import fields, service
from docproof.store import Store

ANSWER = {
    "monthly_rent": {"value": 25000, "quote": "The monthly rent is Rs. 25,000", "page": 1},
    "security_deposit": {"value": 150000, "quote": "a security deposit of Rs. 1,50,000", "page": 1},
    "notice_period": {"value": "three months", "quote": "with two months notice", "page": 1},
    "landlord": {"value": "Ramesh Kulkarni", "quote": "between Ramesh Kulkarni", "page": 1},
    "tenant": {"value": "Priya Nair", "quote": "Priya Nair is the tenant", "page": 1},  # reworded
    "rent_increase": {"value": "5% every year", "quote": "The rent shall increase by 5% every year.", "page": 1},
    "start_date": {"value": "2026-04-01", "quote": "This agreement is made on 1 April 2026", "page": 1},
    "lock_in_period": {"value": None, "quote": None, "page": None},
    "rent_due_day": {"value": "5th", "quote": None, "page": None},
    "term": {"value": "eleven months", "quote": "The term of this agreement is eleven months", "page": 1},
}


@pytest.fixture
def agreement(tmp_path, agreement_pdf):
    store = Store(tmp_path / "data")
    doc = service.process(agreement_pdf, store, fake_llm(overview=AGREEMENT_OVERVIEW))
    return store, doc.document_id


def test_each_value_is_typed_quoted_and_found_on_the_page(agreement):
    store, doc_id = agreement
    llm = fake_llm(fields=ANSWER)
    result = fields.extract_fields(store, doc_id, fields.TEMPLATES["rent_agreement"], llm)
    got = {v.name: v for v in result.values}
    assert got["monthly_rent"].status == "verified" and got["monthly_rent"].boxes
    assert got["security_deposit"].status == "verified"
    assert got["start_date"].status == "verified"  # "1 April 2026" is 2026-04-01
    assert got["term"].status == "verified"
    assert got["landlord"].status == "verified"
    assert got["notice_period"].status == "unverified"
    assert got["notice_period"].problem == "the value is not in the quote"
    # a reworded quote is close to the page but not on it: flagged, never shown as proven
    assert got["tenant"].status == "weak" and got["tenant"].problem.startswith("the quote only roughly matches")
    assert (got["rent_increase"].status, got["rent_increase"].problem) == ("unverified", "the quote is not on the page")
    assert (got["rent_due_day"].status, got["rent_due_day"].problem) == ("unverified", "no quote given")
    assert got["lock_in_period"].status == "missing"
    assert got["property_address"].status == "missing"  # the model left it out altogether
    assert sorted(result.needs_checking) == ["notice_period", "rent_due_day", "rent_increase", "tenant"]

    # the model got a schema with one typed {value, quote, page} per field
    schema = fields.schema_for(fields.TEMPLATES["rent_agreement"])
    assert schema["properties"]["monthly_rent"]["properties"]["value"]["type"] == ["number", "null"]
    assert schema["additionalProperties"] is False and set(schema["required"]) == set(schema["properties"])
    name, parts = llm.calls[-1]
    assert name == "fields" and any("monthly_rent (money)" in p for p in parts if isinstance(p, str))


def test_wrong_types_are_not_accepted(agreement):
    store, doc_id = agreement
    fs = fields.FieldSet(name="check", fields=[fields.FieldSpec(name="rent", type="money"),
                                               fields.FieldSpec(name="start", type="date")])
    llm = fake_llm(fields={"rent": {"value": "about 25k", "quote": "Rs. 25,000", "page": 1},
                           "start": {"value": "1st April", "quote": "1 April 2026", "page": 1}})
    got = {v.name: v for v in fields.extract_fields(store, doc_id, fs, llm).values}
    assert got["rent"].status == "unverified" and got["rent"].problem.startswith("expected a number")
    assert got["start"].status == "unverified" and got["start"].problem.startswith("expected a YYYY-MM-DD date")


def test_field_specs_are_validated():
    with pytest.raises(ValidationError):
        fields.FieldSpec(name="Monthly Rent")
    with pytest.raises(ValidationError):
        fields.FieldSet(name="x", fields=[fields.FieldSpec(name="a"), fields.FieldSpec(name="a")])
    with pytest.raises(ValueError):
        fields.resolve("no_such_template")
    assert fields.resolve(None, [fields.FieldSpec(name="a")]).name == "custom"


def test_many_documents_make_one_table(agreement, tmp_path):
    from conftest import AGREEMENT_LINES, make_pdf

    store, first = agreement
    path = tmp_path / "second.pdf"
    path.write_bytes(make_pdf([*AGREEMENT_LINES, (72, 100, "Second copy")]))
    second = service.process(path, store, fake_llm(overview=AGREEMENT_OVERVIEW)).document_id
    results = fields.extract_many(store, [first, second, "000000000000"], fields.TEMPLATES["rent_agreement"],
                                  fake_llm(fields=ANSWER))
    assert isinstance(results[2], str) and "no stored pages" in results[2]
    columns, records, evidence = fields.table(store, "rent_agreement")
    assert len(records) == 2 and records[0]["monthly_rent"] == 25000
    assert records[0]["needs_checking"] == "tenant, rent_due_day, rent_increase, notice_period"  # template order
    assert ("Monthly rent", "monthly_rent") in columns
    assert {e["status"] for e in evidence} >= {"verified", "unverified", "missing"}
    data, name, _ = fields.export_table(store, "rent_agreement")
    assert name == "rent_agreement.xlsx" and data[:2] == b"PK"
    csv_data, _, _ = fields.export_table(store, "rent_agreement", "csv")
    assert b"Needs checking" in csv_data
    # running it again replaces a document's values instead of adding to them
    fields.extract_fields(store, first, fields.TEMPLATES["rent_agreement"], fake_llm(fields=ANSWER))
    assert len(fields.table(store, "rent_agreement")[1]) == 2
