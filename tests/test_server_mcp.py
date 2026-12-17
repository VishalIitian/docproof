import asyncio

import pytest
from fakes import fake_llm
from fastapi.testclient import TestClient

from invoicelens.mcp_server import build_server
from invoicelens.server import create_app
from invoicelens.store import Store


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
    monkeypatch.setenv("INVOICELENS_API_KEY", "s3cret")
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.get("/").status_code == 200  # the page itself is public; it asks for the key


def test_mcp_tools(tmp_path, invoice_pdf):
    server = build_server(store=Store(tmp_path / "data"), llm=fake_llm())
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"extract_invoice", "ask_invoices", "search_invoices", "list_invoices", "review_queue"}
    result = asyncio.run(server.call_tool("extract_invoice", {"path": str(invoice_pdf)}))
    assert result.structured_content["invoice"]["total"] == 1575.0
    assert asyncio.run(server.call_tool("extract_invoice", {"path": "/nope.pdf"})).structured_content["error"]
