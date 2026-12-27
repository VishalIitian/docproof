"""How fast is the pgvector index, and how often does it miss a neighbour the exact search finds?

    uv run python evals/pgvector_bench.py --url postgresql://... --chunks 20000

Made-up vectors in clusters, the way text about the same subject clusters, not real embeddings: the timings carry
over, the recall only roughly. Uses its own table contents, so point it at an empty database.
"""

from __future__ import annotations

import argparse
import statistics
import tempfile
import time

import numpy as np
from pgvector import Vector

from docproof.pgstore import EF_SEARCH, EMBEDDING_DIM, PgStore
from docproof.store import Store


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", required=True)
    parser.add_argument("--chunks", type=int, default=20_000)
    parser.add_argument("--dim", type=int, default=EMBEDDING_DIM)
    parser.add_argument("--queries", type=int, default=100)
    args = parser.parse_args()
    rng = np.random.default_rng(1)
    centres = rng.normal(size=(200, args.dim))
    noise = 1.0

    def sample(n: int) -> np.ndarray:
        x = centres[rng.integers(len(centres), size=n)] + noise * rng.normal(size=(n, args.dim))
        return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)

    vectors, queries = sample(args.chunks), sample(args.queries)
    with tempfile.TemporaryDirectory() as tmp:
        lite, pg = Store(f"{tmp}/lite"), PgStore(f"{tmp}/pg", args.url, dim=args.dim)
        if pg.stats()["chunks"]:
            raise SystemExit("this database already has chunks in it; use an empty one")
        start = time.perf_counter()
        with pg.pg.cursor() as cur, cur.copy(
                "COPY chunks (doc_id, kind, text, embedding) FROM STDIN WITH (FORMAT BINARY)") as copy:
            copy.set_types(["text", "text", "text", "vector"])
            for i, v in enumerate(vectors):
                copy.write_row((f"d{i // 10}", "page", f"chunk {i}", Vector(v)))
        built = time.perf_counter() - start
        with lite.db:
            lite.db.executemany("INSERT INTO chunks (doc_id, kind, text, embedding) VALUES (?, 'page', ?, ?)",
                                ((f"d{i // 10}", f"chunk {i}", v.tobytes()) for i, v in enumerate(vectors)))

        def timed(store: Store) -> tuple[list[list[int]], float, float]:
            found, ms = [], []
            for q in queries:
                start = time.perf_counter()
                found.append(store.vector_search(q, k=10, min_score=-1))
                ms.append(1000 * (time.perf_counter() - start))
            return found, statistics.median(ms), sorted(ms)[int(0.95 * len(ms)) - 1]

        exact, exact_p50, exact_p95 = timed(lite)
        approx, pg_p50, pg_p95 = timed(pg)
        recall = np.mean([len(set(a) & set(b)) / 10 for a, b in zip(exact, approx, strict=True)])
        pg.pg.execute("TRUNCATE chunks RESTART IDENTITY")
    print(f"{args.chunks} chunks, {args.dim} dimensions, {args.queries} queries, top 10, ef_search {EF_SEARCH}")
    print(f"loaded and indexed in {built:.0f} s")
    print(f"| Search | Median | 95% | Recall@10 |\n|---|---|---|---|\n"
          f"| SQLite, exact | {exact_p50:.0f} ms | {exact_p95:.0f} ms | 100% |\n"
          f"| PostgreSQL, HNSW | {pg_p50:.1f} ms | {pg_p95:.1f} ms | {100 * recall:.1f}% |")


if __name__ == "__main__":
    main()
