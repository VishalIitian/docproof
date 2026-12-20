import asyncio

import pytest
from fakes import fake_llm
from fastapi.testclient import TestClient

from docproof.mcp_server import build_server
from docproof.server import create_app
from docproof.store import Store


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(store=Store(tmp_path / "data"), llm_factory=fake_llm))


def upload(client, path, name="acme.pdf"):
    with open(path, "rb") as f:
        return client.post("/api/extract", files={"file": (name, f, "application/pdf")})


def test_upload_view_ask_and_review(client, invoice_pdf, injection_pdf):
    r = upload(client, invoice_pdf)
    assert r.status_code == 200, r.text
    doc_id = r.json()["document_id"]
    assert client.get(f"/api/documents/{doc_id}").json()["invoice"]["total"] == 1575.0
    page = client.get(f"/api/documents/{doc_id}/pages/1")
    assert page.status_code == 200 and page.headers["content-type"] == "image/png"
    assert client.get("/api/documents").json()[0]["id"] == doc_id

    hostile = upload(client, injection_pdf, "hostile.pdf").json()
    queue = client.get("/api/review").json()
    assert [d["id"] for d in queue] == [hostile["document_id"]]
    review = client.post(f"/api/documents/{hostile['document_id']}/review", json={"status": "approved"})
    assert review.status_code == 200
    assert client.get("/api/review").json() == []

    answer = client.post("/api/ask", json={"question": "widget?"}).json()
    assert answer["found"] and answer["sources"]
    assert client.get("/").status_code == 200


def test_bad_uploads(client, tmp_path):
    exe = tmp_path / "x.exe"
    exe.write_bytes(b"MZ")
    assert upload(client, exe, "x.exe").status_code == 415
    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_bytes(b"MZ not a pdf")
    assert upload(client, fake_pdf).status_code == 422


def test_api_key(client, monkeypatch, invoice_pdf):
    monkeypatch.setenv("DOCPROOF_API_KEY", "s3cret")
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.get("/").status_code == 200  # the page itself is public; it asks for the key


def test_mcp_tools(tmp_path, invoice_pdf, agreement_pdf):
    from fakes import AGREEMENT_OVERVIEW

    store = Store(tmp_path / "data")
    server = build_server(store=store, llm=fake_llm())
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"extract_document", "ask_documents", "extract_fields", "list_field_templates",
                     "search_documents", "list_documents", "review_queue"}
    result = asyncio.run(server.call_tool("extract_document", {"path": str(invoice_pdf)}))
    assert result.structured_content["data"]["total"] == 1575.0
    assert result.structured_content["doc_type"] == "invoice"
    assert asyncio.run(server.call_tool("extract_document", {"path": "/nope.pdf"})).structured_content["error"]
    bad = asyncio.run(server.call_tool("extract_document", {"path": str(invoice_pdf), "doc_type": "poem"}))
    assert "doc_type must be one of" in bad.structured_content["error"]

    other = build_server(store=store, llm=fake_llm(overview=AGREEMENT_OVERVIEW))
    doc = asyncio.run(other.call_tool("extract_document", {"path": str(agreement_pdf)})).structured_content
    assert doc["doc_type"] == "other" and doc["key_facts"][0]["label"] == "Monthly rent"
    answer = asyncio.run(server.call_tool("ask_documents", {"question": "rent?", "document_ids": [
        doc["document_id"]]})).structured_content
    assert answer["claims"][0]["status"] == "unverified"  # the fake answer quotes an invoice line that isn't there
    assert "rent_agreement" in asyncio.run(server.call_tool("list_field_templates", {})).structured_content


def test_documents_of_any_type_and_custom_fields(tmp_path, agreement_pdf):
    from fakes import AGREEMENT_OVERVIEW, claims

    def factory():
        return fake_llm(overview=AGREEMENT_OVERVIEW, fields={
            "rent": {"value": 25000, "quote": "The monthly rent is Rs. 25,000", "page": 1}},
            answer=claims(("Rent is Rs. 25,000.", "S2", "The monthly rent is Rs. 25,000")))

    client = TestClient(create_app(store=Store(tmp_path / "data"), llm_factory=factory))
    doc = upload(client, agreement_pdf, "agreement.pdf").json()
    assert doc["doc_type"] == "other" and doc["title"].startswith("Rent agreement")
    assert client.get("/api/documents?doc_type=other").json()[0]["id"] == doc["document_id"]
    assert client.get("/api/documents?doc_type=invoice").json() == []

    answer = client.post("/api/ask", json={"question": "What is the rent?",
                                           "document_ids": [doc["document_id"]]}).json()
    assert answer["verified"] and answer["claims"][0]["evidence"][0]["boxes"]
    assert client.post("/api/ask", json={"question": "x", "document_ids": ["000000000000"]}).status_code == 422

    assert "offer_letter" in client.get("/api/fields/templates").json()
    got = client.post("/api/fields", json={"document_ids": [doc["document_id"]], "name": "rents",
                                           "fields": [{"name": "rent", "type": "money"}]})
    assert got.status_code == 200, got.text
    assert got.json()[0]["values"][0]["status"] == "verified"
    stored = client.get(f"/api/fields/rents?document_id={doc['document_id']}").json()
    assert stored[0]["name"] == "rent" and stored[0]["value"] == 25000 and stored[0]["bbox"]["page"] == 1
    xlsx = client.get("/api/fields/rents/export")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    bad_template = client.post("/api/fields", json={"document_ids": [doc["document_id"]], "template": "nope"})
    assert bad_template.status_code == 422
    no_doc = client.post("/api/fields", json={"document_ids": ["000000000000"], "template": "rent_agreement"})
    assert no_doc.status_code == 404
