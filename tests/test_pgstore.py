"""The PostgreSQL search index, against the exact SQLite one. Needs a database: DOCPROOF_TEST_PG_URL (CI has one)."""

import os
import random

import pytest

from docproof.store import Chunk, Store, open_store

URL = os.environ.get("DOCPROOF_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not URL or os.environ.get("DOCPROOF_TEST_STORE") == "postgres",
                                reason="needs DOCPROOF_TEST_PG_URL, and the SQLite store to compare with")
DIM = 32


@pytest.fixture
def pg(tmp_path):
    from docproof.pgstore import PgStore

    store = PgStore(tmp_path / "pg", URL, dim=DIM)
    yield store
    store.pg.execute("DROP TABLE chunks")
    store.pg.close()


def fill(*stores, n=400):
    rng = random.Random(1)
    chunks = [Chunk(doc_id=f"d{i % 40}", page=i % 3 or None, kind="summary" if i < 40 else "page",
                    text=f"chunk {i} {rng.choice(['rent', 'cable', 'salary'])} {rng.choice(['pune', 'delhi'])}")
              for i in range(n)]
    vectors = [[rng.gauss(0, 1) for _ in range(DIM)] for _ in chunks]
    for s in stores:
        assert s.add_chunks(chunks, vectors) == list(range(1, n + 1))
    return vectors


def test_the_nearest_chunks_are_the_exact_ones(pg, tmp_path):
    exact = Store(tmp_path / "lite")
    vectors = fill(pg, exact)
    for q in vectors[:25]:
        assert pg.vector_search(q, k=5) == exact.vector_search(q, k=5)
        # few documents allowed: the index must keep looking until it has enough of theirs
        assert pg.vector_search(q, k=5, doc_ids=["d3", "d7"]) == exact.vector_search(q, k=5, doc_ids=["d3", "d7"])
    assert pg.vector_search(vectors[0], doc_ids=[]) == []


def test_chunks_come_back_the_same(pg, tmp_path):
    exact = Store(tmp_path / "lite")
    fill(pg, exact)
    assert pg.chunks([7, 3, 9999]) == exact.chunks([7, 3, 9999])
    assert pg.document_chunks(["d5", "d2"]) == exact.document_chunks(["d5", "d2"])
    assert {c.id for c in pg.summary_chunks(["d5", "d2"])} == {c.id for c in exact.summary_chunks(["d5", "d2"])}
    assert set(pg.keyword_search("cable in pune", k=400)) == set(exact.keyword_search("cable in pune", k=400))
    for s in (pg, exact):
        s.delete_chunks("d5", kind="summary")
        s.delete_chunks("d2")
    assert pg.document_chunks(["d5", "d2"]) == exact.document_chunks(["d5", "d2"])
    assert pg.stats() == exact.stats()


def test_a_question_cant_inject_sql_or_query_syntax(pg):
    fill(pg)
    for q in ("cable'); DROP TABLE chunks; --", "cable & !( | <-> :*", "NEAR( \"", "'"):
        pg.keyword_search(q, doc_ids=["d1'; DROP TABLE chunks; --"])
        pg.keyword_search(q)
    assert pg.stats()["chunks"] == 400


def test_text_with_a_nul_character_and_no_embedding(pg):
    [i] = pg.add_chunks([Chunk(doc_id="x", page=1, kind="page", text="bad\0byte")], None)
    assert pg.chunks([i])[0].text == "badbyte"
    assert pg.vector_search([1.0] * DIM) == []
    assert pg.keyword_search("badbyte") == [i]


def test_another_embedding_size_is_refused(pg, tmp_path):
    from docproof.pgstore import PgStore

    with pytest.raises(ValueError, match="32-dimension"):
        PgStore(tmp_path / "other", URL, dim=64)


def test_the_setting_picks_the_store(pg, tmp_path, monkeypatch):
    assert type(open_store(tmp_path / "a")) is Store
    monkeypatch.setenv("DOCPROOF_PG_URL", URL)
    monkeypatch.setenv("DOCPROOF_EMBEDDING_DIM", str(DIM))
    assert type(open_store(tmp_path / "b")).__name__ == "PgStore"
