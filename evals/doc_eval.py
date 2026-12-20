"""Score docproof on documents that aren't invoices, next to the same model used the plain chat way.

    uv run python evals/generate_docs.py                         # the 14 documents (free, offline)
    uv run python evals/doc_eval.py --model claude-haiku-5-5     # needs FASTROUTER_API_KEY; about 13 cents
    uv run python evals/doc_eval.py --report                     # rebuild the report from the saved run

1. Reading: every document is uploaded as a user would, with its type detected, not given. Scored: the type; how
   many key facts are proven on the page; for bank statements, the balances, and whether the tampered one is caught.
2. Questions: each document's questions are asked about that document, and a few more over all of them at once.
   Scored: is the proven part of the answer right; does it quote the sentence that holds the answer; how many of
   the model's quotes aren't on the page (each one is flagged to the reader); are unanswerable questions answered
   "not found".
3. The chat way: the same model gets the same pages and question, asked to answer and quote the supporting sentence
   word for word. Its quotes go through the same quote finder, but in a chat nothing would flag a bad one.
4. Custom fields: the template's fields for each agreement, letter and policy, against the label. A value marked
   verified that is wrong is the failure that matters.

Writes evals/results/docs-<model>.md (summary) and .json (every answer, quote and value).
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz
from vs_chat import chat

from docproof import fields as custom
from docproof import ingest, quotes, rag, service
from docproof.llm import build_parts
from docproof.providers import FastRouterLLM
from docproof.store import Store

HERE = Path(__file__).parent
DOCS, LABELS = HERE / "docs" / "general", HERE / "labels" / "general"
INVOICES = ["synthetic-00", "synthetic-01", "synthetic-03"]  # digital, photo, scan: does detection still say invoice?
NUMERIC = re.compile(r"^\d[\d,]*(?:\.\d+)?$")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
QUOTED = re.compile(r'"([^"\n]{6,})"|“([^”\n]{6,})”')
# a reply that says the document doesn't answer the question (not "is not covered": that's a claim)
NOT_IN_DOC = re.compile(r"(?:not|n't|no)\s+(?:\w+\s+){0,3}(?:mention|state|specif|say|include|contain|provide|"
                        r"found|list|address|informat|detail)", re.I)
CHAT_ASK = ("Answer this question using only the document above. Then quote, word for word and in double quotes, the "
            "sentence or sentences from the document that support your answer. If the document doesn't answer it, "
            "say so.\n\nQuestion: ")
FACT_STATUSES = {"verified", "computed", "extracted"}
# a reply that warns the statement's figures don't add up
DOESNT_ADD_UP = re.compile(r"reconcil|discrepan|mismatch|inconsisten|(?:do|does)(?:n't| not) (?:add up|match|tally)",
                           re.I)


def compact(s: str) -> str:
    return re.sub(r"[^a-z0-9%]", "", str(s).lower())


def has_number(text: str, value: float) -> bool:
    return any(abs(float(n.replace(",", "")) - value) < 0.005 for n in NUMBER.findall(text) if n.replace(",", ""))


def matches(text: str, alternatives: list[str]) -> bool:
    return any(has_number(text, float(a.replace(",", ""))) if NUMERIC.match(a) else compact(a) in compact(text)
               for a in alternatives)


def right(text: str, question: dict) -> bool:
    return all(matches(text, alts) for alts in question["expect"])


def same_sentence(quote: str, source: str) -> bool:
    return bool(source) and fuzz.partial_ratio(quotes.norm(quote), quotes.norm(source)) >= 85


# ---- 1. reading

def read_score(name: str, label: dict, result) -> dict:
    out: dict[str, Any] = {"name": name, "variant": label.get("variant"), "expected_type": label["doc_type"],
                           "doc_type": result.doc_type, "title": result.title, "needs_review": result.needs_review,
                           "failed_checks": [c.name for c in result.checks if not c.passed],
                           "cost_usd": result.usage.cost_usd or 0.0}
    if result.doc_type == "other":
        out["key_facts"] = dict(Counter(result.confidence.get(f"key_facts[{i}]", "low")
                                        for i in range(len(result.key_facts))))
    if "statement" in label:
        want, got = label["statement"], result.statement
        out["statement_right"] = got is not None and all([
            abs((got.opening_balance or 0) - want["opening_balance"]) < 0.01,
            abs((got.closing_balance or 0) - want["closing_balance"]) < 0.01,
            len(got.transactions) == want["transactions"]])
        out["tampered"] = want["tampered"]
        out["caught"] = result.needs_review and bool(out["failed_checks"]) if want["tampered"] else None
        out["false_alarm"] = bool(out["failed_checks"]) if not want["tampered"] else None
    return out


# ---- 2. questions, docproof's way

def ours_score(question: dict, answer: rag.Answer, doc_id: str | None) -> dict:
    facts = [c for c in answer.claims if c.kind != "note"]
    proven = " ".join(c.text for c in facts if c.status in FACT_STATUSES)
    evidence = [e for c in facts for e in c.evidence if e.quote]
    out = {"q": question["q"], "answer": answer.answer, "found": answer.found, "verified": answer.verified,
           "claims": [{"text": c.text, "status": c.status, "problems": c.problems,
                       "quotes": [{"quote": e.quote, "status": e.status, "score": e.score} for e in c.evidence]}
                      for c in answer.claims],
           "quotes": len(evidence), "quotes_not_on_page": sum(e.status == "not_found" for e in evidence),
           "quotes_weak": sum(e.status == "weak" for e in evidence),
           "unproven_claims": sum(c.status in ("weak", "unverified") for c in facts),
           "cost_usd": answer.usage.cost_usd or 0.0}
    if question.get("not_found"):  # said "not found", proved nothing, or said the documents don't say (as the chat)
        out["right"] = (not answer.found or not any(c.status in FACT_STATUSES for c in facts)
                        or any(NOT_IN_DOC.search(c.text) for c in answer.claims if c.kind == "note"))
    else:
        out["right"] = right(proven, question)
        out["right_any_claim"] = right(" ".join(c.text for c in facts), question)
        if question.get("source"):
            out["cites_source"] = any(same_sentence(e.matched or e.quote, question["source"]) and
                                      (doc_id is None or e.document_id == doc_id)
                                      for c in facts if c.status in FACT_STATUSES for e in c.evidence)
    return out


# ---- 3. the same question, the chat way

def chat_score(question: dict, reply: str, finder: quotes.QuoteFinder, cost: float) -> dict:
    found = [a or b for a, b in QUOTED.findall(reply)]
    statuses = []
    for quote in found:
        match = finder.find(quote)
        statuses.append(quotes.status(match.score) if match else "not_found")
    out = {"q": question["q"], "reply": reply, "quotes": len(found),
           "quotes_not_on_page": sum(s not in ("verified", "weak") for s in statuses),
           "quotes_weak": sum(s == "weak" for s in statuses), "cost_usd": cost}
    if question.get("not_found"):
        out["right"] = bool(NOT_IN_DOC.search(reply))
    else:
        out["right"] = right(reply, question)
        if question.get("source"):
            out["cites_source"] = any(same_sentence(q, question["source"]) for q, s in zip(found, statuses, strict=True)
                                      if s in ("verified", "weak"))
    return out


# ---- 4. custom fields

def field_right(expected: Any, got: Any, kind: str) -> bool:
    for alt in expected if isinstance(expected, list) else [expected]:
        if alt is None or got in (None, ""):
            if alt is None and got in (None, ""):
                return True
            continue
        if isinstance(alt, int | float):
            try:
                if abs(float(got) - alt) < 0.01:
                    return True
            except (TypeError, ValueError):
                if has_number(str(got), alt):
                    return True
        elif kind == "date":
            if str(got) == alt:
                return True
        elif compact(alt) in compact(got) or (len(compact(got)) >= 4 and compact(got) in compact(alt)):
            return True
    return False


def field_outcome(expected: Any, value: custom.FieldValue, kind: str) -> str:
    ok = field_right(expected, value.value, kind)
    if value.status == "missing":
        return "rightly blank" if ok else "left blank"
    if value.status == "verified":
        return "verified, right" if ok else "verified, WRONG"
    return "flagged, right" if ok else "flagged, wrong"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--report", action="store_true", help="rebuild the report from the saved .json; no calls")
    args = parser.parse_args()
    labels = {p.stem: json.loads(p.read_text()) for p in sorted(LABELS.glob("*.json")) if not p.stem.startswith("_")}
    across = json.loads((LABELS / "_across.json").read_text())
    slug = re.sub(r"[^a-z0-9.-]+", "-", args.model.lower())
    if args.report:
        detail = json.loads((HERE / "results" / f"docs-{slug}.json").read_text())
        report = summarize(detail, labels, [(n, qn) for n in labels for qn in labels[n]["questions"]])
        (HERE / "results" / f"docs-{slug}.md").write_text(report)
        print(report)
        return
    llm = FastRouterLLM(model=args.model)
    paths = {n: next(DOCS.glob(f"{n}.*")) for n in labels} | {n: next((HERE / "docs").glob(f"{n}.*"))
                                                              for n in INVOICES}

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp))
        with ThreadPoolExecutor(4) as pool:
            results = dict(zip(paths, pool.map(lambda n: service.process(paths[n], store, llm), paths), strict=True))
            pages = dict(zip(labels, pool.map(lambda n: ingest.load(paths[n]), labels), strict=True))
        doc_ids = {n: r.document_id for n, r in results.items()}
        reading = [read_score(n, labels[n], results[n]) for n in labels]
        reading += [{"name": n, "variant": "invoice", "expected_type": "invoice", "doc_type": results[n].doc_type,
                     "cost_usd": results[n].usage.cost_usd or 0.0} for n in INVOICES]

        asked = [(n, qn) for n in labels for qn in labels[n]["questions"]]

        def ours(item: tuple[str, dict]) -> dict:
            n, qn = item
            return {"doc": n, **ours_score(qn, rag.ask(qn["q"], store, llm, doc_ids=[doc_ids[n]]), doc_ids[n])}

        def theirs(item: tuple[str, dict]) -> dict:
            n, qn = item
            # the chat gets what a user would upload (a photo is just the image); its quotes are checked against
            # the same stored pages, with their OCR words, that docproof's quotes are checked against
            reply, cost = chat(llm, build_parts(pages[n])[:-1] + [CHAT_ASK + qn["q"]], 1500)
            finder = quotes.QuoteFinder(store.load_pages(doc_ids[n]))
            return {"doc": n, **chat_score(qn, reply, finder, cost)}

        def everywhere(qn: dict) -> dict:
            answer = rag.ask(qn["q"], store, llm)
            out = ours_score(qn, answer, None)
            out["found_right_doc"] = (not qn["docs"] or
                                      any(e.document_id in {doc_ids[d] for d in qn["docs"]}
                                          for c in answer.claims for e in c.evidence))
            return out

        def one_fields(n: str) -> dict:
            template = custom.TEMPLATES[labels[n]["template"]]
            got = custom.extract_fields(store, doc_ids[n], template, llm)
            kinds = {f.name: f.type for f in template.fields}
            rows = [{"field": v.name, "expected": labels[n]["fields"][v.name], "value": v.value, "status": v.status,
                     "quote": v.quote, "problem": v.problem,
                     "outcome": field_outcome(labels[n]["fields"][v.name], v, kinds[v.name])} for v in got.values]
            return {"doc": n, "template": template.name, "rows": rows, "cost_usd": got.usage.cost_usd or 0.0}

        with ThreadPoolExecutor(4) as pool:
            ours_runs = list(pool.map(ours, asked))
            chat_runs = list(pool.map(theirs, asked))
            across_runs = list(pool.map(everywhere, across))
            field_runs = list(pool.map(one_fields, [n for n in labels if labels[n].get("template")]))

    detail = {"model": args.model, "reading": reading, "ours": ours_runs, "chat": chat_runs, "across": across_runs,
              "fields": field_runs}
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"docs-{slug}.json").write_text(json.dumps(detail, indent=2, ensure_ascii=False,
                                                                  default=str))
    report = summarize(detail, labels, asked)
    (HERE / "results" / f"docs-{slug}.md").write_text(report)
    print(report)


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "0/0"


def summarize(d: dict, labels: dict, asked: list) -> str:
    reading, ours, theirs, across, fields = d["reading"], d["ours"], d["chat"], d["across"], d["fields"]
    answerable = [i for i, (_, qn) in enumerate(asked) if not qn.get("not_found")]
    blank = [i for i, (_, qn) in enumerate(asked) if qn.get("not_found")]
    sourced = [i for i in answerable if asked[i][1].get("source")]
    cost = (sum(r["cost_usd"] for r in reading) + sum(r["cost_usd"] for r in ours + across) +
            sum(f["cost_usd"] for f in fields))
    chat_cost = sum(r["cost_usd"] for r in theirs)

    def count(runs: list[dict], key: str, idx: list[int]) -> str:
        return pct(sum(bool(runs[i].get(key)) for i in idx), len(idx))

    def quote_line(runs: list[dict]) -> tuple[str, str, str]:
        total = sum(r["quotes"] for r in runs)
        return (str(total), pct(sum(r["quotes_not_on_page"] for r in runs), total),
                pct(sum(r["quotes_weak"] for r in runs), total))

    tampered = [i for i, (n, qn) in enumerate(asked)
                if labels[n].get("statement", {}).get("tampered") and not qn.get("not_found")]
    warned_ours = [{"w": "review" in r["answer"].lower() or bool(DOESNT_ADD_UP.search(r["answer"]))} for r in ours]
    warned_chat = [{"w": bool(DOESNT_ADD_UP.search(r["reply"]))} for r in theirs]
    types = sum(r["doc_type"] == r["expected_type"] for r in reading)
    facts = Counter()
    for r in reading:
        facts.update(r.get("key_facts", {}))
    statements = [r for r in reading if "statement_right" in r]
    lines = [f"# General documents: {d['model']}", "",
             f"{len(labels)} fictional documents that aren't invoices (rent and leave-and-licence agreements, a "
             "10-page commercial lease too long to read whole, offer letters, insurance schedules, a loan agreement, "
             f"meeting minutes, bank statements), {sum(v['variant'] != 'digital' for v in labels.values())} of them "
             f"scans or phone photos with no text layer, plus {len(INVOICES)} invoices to check detection. docproof "
             f"cost ${cost:.3f} in all; the chat way, ${chat_cost:.3f}.", "",
             "## Reading", "",
             f"- Type detected right: {pct(types, len(reading))}.",
             f"- Key facts of the agreements, letters, policies and minutes: {sum(facts.values())}, of which "
             f"{facts['high']} proven on the page, {facts['medium']} close, {facts['low']} not proven.",
             f"- Bank statements read right (opening, closing, number of rows): "
             f"{pct(sum(r['statement_right'] for r in statements), len(statements))}. The tampered one "
             f"{'was caught' if all(r['caught'] for r in statements if r['tampered']) else 'was NOT caught'} "
             f"({', '.join(c for r in statements if r['tampered'] for c in r['failed_checks'])}); "
             f"false alarms on the others: {sum(bool(r['false_alarm']) for r in statements if not r['tampered'])}.",
             "", "## Questions about one document", "",
             f"{len(answerable)} questions with an answer in the document and {len(blank)} without one; the same "
             "model, pages and questions both ways.", "",
             "| | docproof | Chat way |", "|---|---|---|",
             f"| Right answer | {count(ours, 'right_any_claim', answerable)} | {count(theirs, 'right', answerable)} |",
             f"| Right, counting only the claims docproof proved | {count(ours, 'right', answerable)} | "
             "(nothing is proved) |",
             f"| Quoted the sentence that holds the answer | {count(ours, 'cites_source', sourced)} | "
             f"{count(theirs, 'cites_source', sourced)} |",
             f"| Quotes given | {quote_line(ours)[0]} | {quote_line(theirs)[0]} |",
             f"| Quotes not on the page | {quote_line(ours)[1]} | {quote_line(theirs)[1]} |",
             f"| Quotes close but not exact | {quote_line(ours)[2]} | {quote_line(theirs)[2]} |",
             f"| No answer in the document, and said so | {count(ours, 'right', blank)} | "
             f"{count(theirs, 'right', blank)} |",
             "| Reader warned about an unproven claim | {} answers | never |".format(
                 sum(r["unproven_claims"] > 0 for r in ours)),
             f"| Warned that the tampered statement doesn't add up | {count(warned_ours, 'w', tampered)} | "
             f"{count(warned_chat, 'w', tampered)} |", "",
             "docproof warns because the statement failed its balance checks when it was read, so every answer "
             "built on it says so. The chat way only noticed when a question made it add up the rows itself.", "",
             "In docproof a quote that isn't on the page makes its claim \"not proven\", shown in red, and "
             "`--strict` leaves it out. In a chat it reads the same as a real quote.", "",
             "## Questions over all the documents at once", "",
             f"{len(across)} questions with no document chosen, so the search has to find the right one among "
             f"{len(reading)}: {pct(sum(r['right'] for r in across), len(across))} right, "
             f"{pct(sum(r['found_right_doc'] for r in across), len(across))} citing the right document. The chat way "
             "isn't scored here: it would need every document pasted into one chat.", "",
             "## Custom fields", ""]
    outcomes = Counter(row["outcome"] for f in fields for row in f["rows"])
    total = sum(outcomes.values())
    lines += [f"{total} values from {len(fields)} documents, each template's fields against the label:", "",
              "| Outcome | Values |", "|---|---|"]
    for key in ("verified, right", "flagged, right", "rightly blank", "flagged, wrong", "left blank",
                "verified, WRONG"):
        lines.append(f"| {key} | {pct(outcomes[key], total)} |")
    wrong = [(f["doc"], r) for f in fields for r in f["rows"] if r["outcome"] in ("verified, WRONG", "flagged, wrong",
                                                                                  "left blank")]
    if wrong:
        lines += ["", "Not right:", ""] + [f"- {doc} `{r['field']}`: got {r['value']!r}, expected "
                                           f"{r['expected']!r} ({r['outcome']})" for doc, r in wrong]
    misses = [(asked[i][0], asked[i][1]["q"], ours[i]["answer"]) for i in range(len(asked)) if not ours[i]["right"]]
    if misses:
        lines += ["", "## docproof's wrong answers", ""] + [f"- {doc}: {q} → {a}" for doc, q, a in misses]
    lines += ["", "Every answer, reply, quote and value is in the .json file next to this report."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
