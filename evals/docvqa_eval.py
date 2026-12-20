"""docproof on real documents: a fixed sample of DocVQA questions.

DocVQA (Mathew, Karatzas and Jawahar, WACV 2021) asks questions about real scanned pages from the UCSF Industry
Documents Library: letters, forms, tables, reports and memos, many of them typewritten, faxed or photocopied
decades ago. The answers were written by people. This takes a fixed random sample of its validation questions,
uploads each page to docproof as a user would (type detected, not given), asks the question about that page, and
asks the same model the same question the chat way.

A right answer contains one of the people's answers (case and punctuation ignored; numbers compared as numbers).
That's looser than the benchmark's own ANLS score, which compares a short answer string, so these numbers aren't
comparable with published DocVQA results: docproof answers in sentences, not in short strings.

    uv run python evals/docvqa_eval.py --fetch --n 50     # download the sample (about 10 MB) into evals/real/docvqa
    uv run python evals/docvqa_eval.py --model claude-haiku-5-5
    uv run python evals/docvqa_eval.py --report            # rebuild the report from the saved .json

The pages stay in evals/real/ (gitignored); only the scores are committed. The sample comes from the Hugging Face
copy at lmms-lab-encoder/DocVQA (Apache-2.0).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from doc_eval import FACT_STATUSES, QUOTED, compact, has_number, pct
from vs_chat import chat

from docproof import ingest, quotes, rag, service
from docproof.llm import build_parts
from docproof.providers import FastRouterLLM
from docproof.store import Store

HERE = Path(__file__).parent
DATA = HERE / "real" / "docvqa"
ROWS = "https://datasets-server.huggingface.co/rows"
DATASET = {"dataset": "lmms-lab-encoder/DocVQA", "config": "DocVQA", "split": "validation"}
VALIDATION_ROWS = 5349
SEED = 2026
NUMBER_ONLY = re.compile(r"^[$₹€£]?\s*-?\d[\d,]*(?:\.\d+)?\s*%?$")
CHAT_ASK = ("Answer this question using only the document above. Put the short answer on the first line by itself, "
            "then quote, word for word and in double quotes, the words from the document that support it. If the "
            "document doesn't answer it, say so.\n\nQuestion: ")


# ---- the sample

def _get(url: str) -> bytes:
    """GET with a few patient retries: the Hugging Face rows API rate-limits bursts (429)."""
    for attempt in range(6):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 5:
                raise
            time.sleep(10 * (attempt + 1))
    raise AssertionError("unreachable")


def fetch(n: int) -> None:
    """Downloads the sample, resuming where an earlier run stopped."""
    DATA.mkdir(parents=True, exist_ok=True)
    saved = DATA / "questions.json"
    questions = json.loads(saved.read_text()) if saved.exists() else []
    done = {q["offset"] for q in questions}
    for offset in sorted(random.Random(SEED).sample(range(VALIDATION_ROWS), n)):
        if offset in done:
            continue
        query = urllib.parse.urlencode({**DATASET, "offset": offset, "length": 1})
        row = json.loads(_get(f"{ROWS}?{query}"))["rows"][0]["row"]
        data = _get(row["image"]["src"])
        suffix = ".png" if data.startswith(b"\x89PNG") else ".jpg" if data.startswith(b"\xff\xd8\xff") else None
        if suffix is None:
            raise SystemExit(f"row {offset}: the image is neither PNG nor JPEG")
        name = f"{row['questionId']}{suffix}"
        (DATA / name).write_bytes(data)
        questions.append({"offset": offset, "id": row["questionId"], "question": row["question"],
                          "answers": row["answers"], "types": row["question_types"], "doc": row["ucsf_document_id"],
                          "page": row["ucsf_document_page_no"], "file": name})
        saved.write_text(json.dumps(sorted(questions, key=lambda q: q["offset"]), indent=2, ensure_ascii=False))
        print(f"{offset:5d}  {name}  {row['question'][:70]}")
        time.sleep(1)
    print(f"{len(questions)} questions in {DATA}")


# ---- scoring

def answer_in(text: str, answers: list[str]) -> bool:
    """One of the people's answers is in the text: numbers as numbers, everything else ignoring case and punctuation."""
    for answer in answers:
        if NUMBER_ONLY.match(answer.strip()):
            value = float(re.sub(r"[^\d.\-]", "", answer))
            if has_number(text, value):
                return True
        elif compact(answer) and compact(answer) in compact(text):
            return True
    return False


def ours_score(question: dict, answer: rag.Answer) -> dict:
    facts = [c for c in answer.claims if c.kind != "note"]
    proven = [c for c in facts if c.status in FACT_STATUSES]
    evidence = [e for c in facts for e in c.evidence if e.quote]
    right_proven = answer_in(" ".join(c.text for c in proven), question["answers"])
    right_any = answer_in(" ".join(c.text for c in facts), question["answers"])
    if right_proven:
        outcome = "proven, right"
    elif right_any:
        outcome = "right, not proven"
    elif proven:
        outcome = "proven, but not the answer"
    else:
        outcome = "wrong or not found, flagged"
    return {"id": question["id"], "q": question["question"], "answers": question["answers"],
            "types": question["types"], "answer": answer.answer, "found": answer.found, "verified": answer.verified,
            "outcome": outcome, "right": right_any,
            "claims": [{"text": c.text, "status": c.status, "problems": c.problems,
                        "quotes": [{"quote": e.quote, "status": e.status, "score": e.score} for e in c.evidence]}
                       for c in answer.claims],
            "quotes": len(evidence), "quotes_not_on_page": sum(e.status == "not_found" for e in evidence),
            "quotes_weak": sum(e.status == "weak" for e in evidence),
            "cost_usd": answer.usage.cost_usd or 0.0}


def chat_score(question: dict, reply: str, finder: quotes.QuoteFinder, cost: float) -> dict:
    found = [a or b for a, b in QUOTED.findall(reply)]
    statuses = []
    for quote in found:
        match = finder.find(quote)
        statuses.append(quotes.status(match.score) if match else "not_found")
    first_line = reply.strip().splitlines()[0] if reply.strip() else ""
    return {"id": question["id"], "q": question["question"], "reply": reply,
            "right": answer_in(reply, question["answers"]),
            "short_right": answer_in(first_line, question["answers"]),
            "quotes": len(found), "quotes_not_on_page": sum(s == "not_found" for s in statuses),
            "quotes_weak": sum(s == "weak" for s in statuses), "cost_usd": cost}


# ---- the run

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--fetch", action="store_true", help="download the sample, then stop")
    parser.add_argument("--n", type=int, default=50, help="how many questions to sample (with --fetch)")
    parser.add_argument("--report", action="store_true", help="rebuild the report from the saved .json; no calls")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.n)
        return
    slug = re.sub(r"[^a-z0-9.-]+", "-", args.model.lower())
    out = HERE / "results" / f"docvqa-{slug}"
    if args.report:
        report = summarize(json.loads(out.with_suffix(".json").read_text()))
        out.with_suffix(".md").write_text(report)
        print(report)
        return

    questions = json.loads((DATA / "questions.json").read_text())
    llm = FastRouterLLM(model=args.model)
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp))
        files = sorted({q["file"] for q in questions})
        with ThreadPoolExecutor(4) as pool:
            results = dict(zip(files, pool.map(lambda f: service.process(DATA / f, store, llm), files), strict=True))
            pages = dict(zip(files, pool.map(lambda f: ingest.load(DATA / f), files), strict=True))

        reading = [{"file": f, "doc_type": r.doc_type, "title": r.title, "needs_review": r.needs_review,
                    "review_reasons": r.review_reasons,
                    "words": sum(len(p.words) for p in store.load_pages(r.document_id)),
                    "key_facts": dict(Counter(r.confidence.get(f"key_facts[{i}]", "low")
                                              for i in range(len(r.key_facts)))),
                    "cost_usd": r.usage.cost_usd or 0.0} for f, r in results.items()]

        def ours(q: dict) -> dict:
            doc_id = results[q["file"]].document_id
            return ours_score(q, rag.ask(q["question"], store, llm, doc_ids=[doc_id]))

        def theirs(q: dict) -> dict:
            reply, cost = chat(llm, build_parts(pages[q["file"]])[:-1] + [CHAT_ASK + q["question"]], 800)
            finder = quotes.QuoteFinder(store.load_pages(results[q["file"]].document_id))
            return chat_score(q, reply, finder, cost)

        with ThreadPoolExecutor(4) as pool:
            ours_runs = list(pool.map(ours, questions))
            chat_runs = list(pool.map(theirs, questions))

    detail = {"model": args.model, "n": len(questions), "reading": reading, "ours": ours_runs, "chat": chat_runs}
    out.parent.mkdir(exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(detail, indent=2, ensure_ascii=False, default=str))
    report = summarize(detail)
    out.with_suffix(".md").write_text(report)
    print(report)


def summarize(d: dict) -> str:
    ours, chat_runs, reading = d["ours"], d["chat"], d["reading"]
    n = len(ours)
    outcomes = Counter(r["outcome"] for r in ours)
    q_ours = sum(r["quotes"] for r in ours)
    q_chat = sum(r["quotes"] for r in chat_runs)
    cost_read = sum(r["cost_usd"] for r in reading)
    cost_ours = cost_read + sum(r["cost_usd"] for r in ours)
    cost_chat = sum(r["cost_usd"] for r in chat_runs)
    words = sorted(r["words"] for r in reading)
    proven_facts = sum(r["key_facts"].get("high", 0) + r["key_facts"].get("medium", 0) for r in reading)
    lines = [
        f"# docproof on real documents: DocVQA ({d['model']})", "",
        f"{n} questions sampled at random (seed {SEED}) from the {VALIDATION_ROWS:,} DocVQA validation questions: "
        "real scanned pages (letters, forms, tables, reports) from the UCSF Industry Documents Library, with "
        "answers written by people. Each page was uploaded to docproof with no type given, and the question asked "
        "about that page. The same model got the same page and question the chat way.", "",
        "A right answer contains one of the people's answers (case and punctuation ignored, numbers as numbers). "
        "That's looser than DocVQA's own ANLS metric, so these numbers can't be compared with published results.", "",
        "## Answers", "",
        "| | docproof | Chat way |", "|---|---|---|",
        f"| Right answer | {pct(sum(r['right'] for r in ours), n)} | {pct(sum(r['right'] for r in chat_runs), n)} |",
        f"| ...as the short first line (chat) | | {pct(sum(r['short_right'] for r in chat_runs), n)} |",
        f"| Right, and every claim proven on the page | {pct(outcomes['proven, right'], n)} | (nothing is checked) |",
        f"| Quotes not on the page | {sum(r['quotes_not_on_page'] for r in ours)} of {q_ours} | "
        f"{sum(r['quotes_not_on_page'] for r in chat_runs)} of {q_chat} |",
        f"| Quotes only roughly on the page | {sum(r['quotes_weak'] for r in ours)} of {q_ours} | "
        f"{sum(r['quotes_weak'] for r in chat_runs)} of {q_chat} |",
        f"| Cost | ${cost_ours:.3f} (reading ${cost_read:.3f}) | ${cost_chat:.3f} |", "",
        "## What docproof told the reader", "",
        "| Outcome | Questions |", "|---|---|",
        *[f"| {o} | {outcomes[o]} |" for o in ("proven, right", "right, not proven", "wrong or not found, flagged",
                                                "proven, but not the answer")], "",
        "\"Proven, but not the answer\" is the case that matters most: a claim marked proven that doesn't contain "
        "the people's answer. Each one is listed below to check by hand: it may be a wrong answer whose quote is "
        "really on the page, or a right one worded differently from the label.", "",
        "## Reading the pages", "",
        f"- Types detected: {dict(Counter(r['doc_type'] for r in reading))}",
        f"- Sent to review: {sum(r['needs_review'] for r in reading)} of {len(reading)} pages",
        f"- Words found on a page (OCR or text layer): median {words[len(words) // 2] if words else 0}, "
        f"fewest {words[0] if words else 0}",
        f"- Key facts proven on the page: {proven_facts} of {sum(sum(r['key_facts'].values()) for r in reading)}", "",
        "## To check by hand", ""]
    for r in ours:
        if r["outcome"] in ("proven, but not the answer", "right, not proven", "wrong or not found, flagged"):
            claims = "; ".join(f"[{c['status']}] {c['text']}" for c in r["claims"])
            lines.append(f"- **{r['outcome']}** · {r['q']} → people: {' / '.join(r['answers'][:3])} · docproof: "
                         f"{claims[:300]}")
    misses = [c for c in chat_runs if not c["right"]]
    if misses:
        lines += ["", "Chat way, not right:", ""]
        lines += [f"- {c['q']} → {c['reply'].strip().splitlines()[0][:160] if c['reply'].strip() else '(empty)'}"
                  for c in misses]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
