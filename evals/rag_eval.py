"""Score the question answering (RAG) on the 30 synthetic invoices, where every right answer is known.

    uv run python evals/rag_eval.py --model claude-haiku-5-5

Extraction is taken out of the picture: each invoice goes through the normal pipeline and index, but with a stand-in
for the extraction call that returns its label. So a wrong answer here is the question answering's fault, not a
misread. The questions cover each route: totals, a per-supplier ranking, a per-month breakdown, an average, a count,
a list, which invoices include an item, a lookup in the page text, and two questions with no answer. Results go to
evals/results/rag-<model>.md and .json. It costs about a cent with Haiku 5.5.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from docproof import pipeline, rag
from docproof.ingest import SUPPORTED_SUFFIXES
from docproof.models import Usage
from docproof.providers import LLM, default_model, get_llm
from docproof.store import Store, file_sha256

HERE = Path(__file__).parent
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


class LabelAsExtraction:
    """The extraction call returns the label; planning, answering and embeddings go to the real model."""

    def __init__(self, real: LLM, invoice: dict):
        self.real, self.invoice, self.model = real, invoice, real.model

    def json(self, system: str, parts: list, schema: dict, name: str,
             max_tokens: int = 16000) -> tuple[dict, Usage]:
        if name == "invoice":
            return dict(self.invoice), Usage(model="label")
        return self.real.json(system, parts, schema, name, max_tokens)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.real.embed(texts)


def load_labels() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in sorted((HERE / "labels").glob("synthetic-*.json"))}


def build_store(store: Store, llm: LLM, labels: dict[str, dict]) -> dict[str, str]:
    """Store every invoice as its label says. Returns {label name: document id}."""
    def one(name: str) -> tuple[str, str]:
        doc = next(HERE / "docs" / f"{name}{s}" for s in sorted(SUPPORTED_SUFFIXES)
                   if (HERE / "docs" / f"{name}{s}").exists())
        invoice = {k: v for k, v in labels[name].items() if not k.startswith("_")}
        stand_in = LabelAsExtraction(llm, invoice)
        result, pages = pipeline.run(doc, llm=stand_in, doc_type="invoice")
        doc_id = store.save(result, pages, doc.name, file_sha256(doc), source=doc)
        rag.index_document(store, stand_in, doc_id, result, pages)
        return name, doc_id

    with ThreadPoolExecutor(6) as pool:
        return dict(pool.map(one, labels))


def questions(labels: dict[str, dict]) -> list[dict]:
    inv = list(labels.values())

    def tax(i: dict) -> float:
        return sum(i[t] or 0 for t in ("cgst", "sgst", "igst"))

    by_seller, by_month = defaultdict(float), defaultdict(float)
    for i in inv:
        by_seller[i["seller_name"]] += i["total"]
        by_month[i["invoice_date"][:7]] += i["total"]
    top_seller = max(by_seller, key=by_seller.__getitem__)
    top_month = max(by_month, key=by_month.__getitem__)
    lotus = [i["total"] for i in inv if i["seller_name"] == "Lotus Stationers"]
    items = Counter(it["description"] for i in inv for it in i["line_items"])
    item = min((n, d) for d, n in items.items() if n >= 2)[1]  # the rarest item that's on more than one invoice
    digital = next(name for name, i in labels.items() if i["_meta"]["variant"] == "digital")
    return [
        {"kind": "total", "q": "What is the combined total of all invoices from Bluefin Office Supplies?",
         "number": round(sum(i["total"] for i in inv if i["seller_name"] == "Bluefin Office Supplies"), 2)},
        {"kind": "total", "q": "What is the combined total of all the invoices?",
         "number": round(sum(i["total"] for i in inv), 2)},
        {"kind": "total", "q": "How much GST (CGST + SGST + IGST) was charged in total on invoices dated April to "
         "June 2026?",
         "number": round(sum(tax(i) for i in inv if "2026-04-01" <= i["invoice_date"] <= "2026-06-30"), 2)},
        {"kind": "total", "q": "What is the combined total of the invoices billed to Harbor Logistics?",
         "number": round(sum(i["total"] for i in inv if i["buyer_name"] == "Harbor Logistics"), 2)},
        {"kind": "count", "q": "How many invoices are from Kaveri Electricals?",
         "number": sum(i["seller_name"] == "Kaveri Electricals" for i in inv)},
        {"kind": "average", "q": "What is the average invoice total from Lotus Stationers?",
         "number": round(sum(lotus) / len(lotus), 2)},
        {"kind": "ranking", "q": "Which supplier has the highest combined invoice total, and what is that total?",
         "number": round(by_seller[top_seller], 2), "names": [top_seller]},
        {"kind": "ranking", "q": "In which month of 2026 did we spend the most on invoices, and how much?",
         "number": round(by_month[top_month], 2), "month": top_month},
        {"kind": "list", "q": "List the invoice numbers of all invoices from Saffron Textiles.",
         "numbers": [i["invoice_number"] for i in inv if i["seller_name"] == "Saffron Textiles"]},
        {"kind": "item", "q": f"Which invoices included {item.split(' (')[0].lower()}? Give their invoice numbers.",
         "numbers": [i["invoice_number"] for i in inv if any(it["description"] == item for it in i["line_items"])],
         "docs": [n for n, i in labels.items() if any(it["description"] == item for it in i["line_items"])]},
        {"kind": "lookup", "q": f"What is the seller's GSTIN on invoice {labels[digital]['invoice_number']}?",
         "names": [labels[digital]["seller_gstin"]], "docs": [digital]},
        {"kind": "not found", "q": "How much did we pay Tata Motors?", "not_found": True},
        {"kind": "not found", "q": "Which invoice included a forklift?", "not_found": True},
    ]


def compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def has_number(text: str, value: float) -> bool:
    found = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]
    return any(abs(n - value) <= (0 if isinstance(value, int) else 0.5) for n in found)


def grade(q: dict, a: rag.Answer, doc_ids: dict[str, str]) -> dict:
    text = a.answer
    if q.get("not_found"):
        ok = not a.found
    else:
        ok = a.found
        if "number" in q:
            ok &= has_number(text, q["number"])
        if "names" in q:
            ok &= all(compact(n) in compact(text) for n in q["names"])
        if "numbers" in q:
            ok &= all(compact(n) in compact(text) for n in q["numbers"])
        if "month" in q:
            month = MONTHS[int(q["month"][5:]) - 1]
            ok &= month.lower() in text.lower() or q["month"] in text
    cited = {s.document_id for s in a.sources}
    cites = (sum(doc_ids[d] in cited for d in q["docs"]), len(q["docs"])) if "docs" in q else None
    return {"kind": q["kind"], "q": q["q"], "correct": bool(ok), "answer": text, "found": a.found,
            "intent": a.plan.intent if a.plan else None, "group_by": a.plan.group_by if a.plan else None,
            "computed": a.computed, "sources": len(a.sources), "cites_expected": cites,
            "cost_usd": a.usage.cost_usd or 0.0}


def truth(q: dict) -> str:
    if q.get("not_found"):
        return "(nothing on file)"
    parts = list(q.get("names", [])) + ([q["month"]] if "month" in q else [])
    if "number" in q:
        parts.append(f"{q['number']:,.2f}" if isinstance(q["number"], float) else str(q["number"]))
    if "numbers" in q:
        parts.append(", ".join(q["numbers"]))
    return "; ".join(parts)


def summarize(model: str, qs: list[dict], graded: list[dict]) -> str:
    right = sum(g["correct"] for g in graded)
    cost = sum(g["cost_usd"] for g in graded)
    cites = [g["cites_expected"] for g in graded if g["cites_expected"]]
    lines = [f"# Question answering eval: {model}", "",
             f"{len(graded)} questions over the 30 synthetic invoices, stored exactly as labeled (extraction is not "
             f"being tested here). {right} of {len(graded)} answered right; questions cost ${cost:.4f} in all.", ""]
    if cites:
        lines += [f"Search and lookup answers cited {sum(c[0] for c in cites)} of the {sum(c[1] for c in cites)} "
                  "invoices they should have.", ""]
    lines += ["| Kind | Question | Right answer | Route | Result |", "|---|---|---|---|---|"]
    for q, g in zip(qs, graded, strict=True):
        route = g["intent"] or "?"
        if g["group_by"]:
            route += f" by {g['group_by']}"
        lines.append(f"| {g['kind']} | {q['q']} | {truth(q)} | {route} | {'✅' if g['correct'] else '❌'} |")
    lines += ["", "Every answer in full is in the .json file next to this report."]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=default_model())
    args = parser.parse_args()
    labels = load_labels()
    llm = get_llm(args.model)
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(tmp)
        doc_ids = build_store(store, llm, labels)
        qs = questions(labels)
        with ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda q: rag.ask(q["q"], store, llm), qs))
    graded = [grade(q, a, doc_ids) for q, a in zip(qs, answers, strict=True)]
    slug = re.sub(r"[^a-z0-9.-]+", "-", args.model.lower())
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"rag-{slug}.json").write_text(json.dumps(graded, indent=2, ensure_ascii=False, default=str))
    report = summarize(args.model, qs, graded)
    (out / f"rag-{slug}.md").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
