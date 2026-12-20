import json

from fakes import AGREEMENT_OVERVIEW, claims, fake_llm

from docproof import cli


def test_extract_ask_and_fields_from_the_command_line(tmp_path, agreement_pdf, monkeypatch, capsys):
    monkeypatch.setenv("DOCPROOF_DATA_DIR", str(tmp_path / "data"))
    llm = fake_llm(overview=AGREEMENT_OVERVIEW,
                   answer=claims(("The rent is Rs. 25,000.", "S2", "The monthly rent is Rs. 25,000"),
                                 ("Pets are allowed.", "S2", "Pets are welcome.")),
                   fields={"monthly_rent": {"value": 25000, "quote": "The monthly rent is Rs. 25,000", "page": 1}})
    monkeypatch.setattr(cli, "get_llm", lambda model=None: llm)

    assert cli.main(["extract", str(agreement_pdf), "--type", "other", "--out", str(tmp_path / "a.json")]) == 0
    doc_id = json.loads((tmp_path / "a.json").read_text())["document_id"]
    capsys.readouterr()

    assert cli.main(["ask", "What is the rent?", "--doc", doc_id]) == 0
    out = capsys.readouterr().out
    assert "The rent is Rs. 25,000.\n    ✓ verified (S2 p1)" in out
    assert "✗ not proven" in out and "quote not found in S2" in out
    assert "Not fully verified: 1 of 2 claims could not be proven." in out
    assert cli.main(["ask", "What is the rent?", "--doc", doc_id, "--strict"]) == 0
    assert "Pets" not in capsys.readouterr().out

    assert cli.main(["fields", "extract", "rent_agreement", doc_id]) == 0
    assert "monthly_rent: 25000  [verified]" in capsys.readouterr().out
    assert cli.main(["fields", "extract", "--field", "rent:money:monthly rent", doc_id]) == 0
    assert cli.main(["fields", "export", "rent_agreement", "--out", str(tmp_path / "t.xlsx")]) == 0
    assert (tmp_path / "t.xlsx").read_bytes()[:2] == b"PK"
    assert cli.main(["fields", "extract", "--field", "Bad Name:money", doc_id]) == 1  # a clean error, not a crash
    assert cli.main(["list", "--type", "other"]) == 0
    assert doc_id in capsys.readouterr().out
