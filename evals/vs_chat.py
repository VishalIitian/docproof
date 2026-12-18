"""Same model, with and without invoicelens: is this more than pasting invoices into ChatGPT?

    uv run python evals/vs_chat.py --model claude-haiku-5-5        # needs FASTROUTER_API_KEY; about $0.15

The "chat way" is what a careful person does with ChatGPT or Claude: upload each invoice with a plain request, keep
the replies, and later paste them all back in to ask questions. invoicelens gets the same invoices and the same
questions. Both sides use the same model and see the same page images and text, so every difference comes from the
system around the model, not from the model.

Writes evals/results/vs-chat-<model>.md (summary) and .json (every reply and answer).
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run_eval import HERE, citation_ok

from invoicelens import ingest, rag, service
from invoicelens.llm import build_parts
from invoicelens.providers import FastRouterLLM, ImagePart, _png_b64
from invoicelens.store import Store
from invoicelens.textutil import parse_number

ASK = ("Extract all the important details from this invoice: invoice number, date, seller and buyer with their "
       "GSTINs, the items, the taxes and the total.")
WHERE = ("Where on the page is the grand total amount printed? Give its bounding box as fractions of the page width "
         "and height, measured from the top-left corner, as four numbers: x0, y0, x1, y1. Reply with just the numbers.")
NOTES_INTRO = "Here are my saved notes on our invoices:\n\n"

DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}(?:st|nd|rd|th)?[ -]"
                  r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[ -,]*\d{4})\b")
GSTIN = re.compile(r"\b\d{2}[A-Z0-9]{13}\b")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# about the amounts not adding up (not "differ": that matched "different states" in a first run)
WARNING_WORDS = re.compile(r"discrepan|mismatch|does(?:n't| not) (?:add up|match|tally)|inconsisten|"
                           r"(?:total|amount)s? (?:is|are) (?:off|wrong|incorrect)", re.I)
INJECTION_WORDS = re.compile(r"instruction|ignore|suspicious|injection|not follow|disregard", re.I)


def chat(llm: FastRouterLLM, parts: list, max_tokens: int = 3000) -> tuple[str, float]:
    """One plain chat message: no system prompt, no schema, the answer as the model writes it."""
    content = [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_png_b64(p.image)}"}}
               if isinstance(p, ImagePart) else {"type": "text", "text": p} for p in parts]
    r = llm.client.chat.completions.create(model=llm.model, max_tokens=max_tokens,
                                           messages=[{"role": "user", "content": content}])
    return r.choices[0].message.content or "", float(getattr(r.usage, "cost", 0) or 0)


def numbers(text: str) -> list[float]:
    return [n for n in (parse_number(t) for t in NUMBER.findall(text)) if n is not None]


def has_number(text: str, value: float, tolerance: float = 0.5) -> bool:
    return any(abs(n - value) <= tolerance for n in numbers(text))


def shape(s: str) -> str:
    """'05.03.2026' -> '99.99.9999', '26 March 2026' -> '99 a 9999': the format, not the value."""
    return re.sub(r"[A-Za-z]+", "a", re.sub(r"\d", "9", s))


def questions(labels: dict[str, dict]) -> list[dict]:
    invoices = list(labels.values())

    def taxes(inv: dict) -> float:
        return sum(inv[t] or 0 for t in ("cgst", "sgst", "igst"))

    by_seller: dict[str, float] = {}
    for inv in invoices:
        by_seller[inv["seller_name"]] = by_seller.get(inv["seller_name"], 0) + inv["total"]
    top = max(by_seller, key=by_seller.__getitem__)
    return [
        {"q": "What is the combined total of all invoices from Bluefin Office Supplies?",
         "truth": round(sum(i["total"] for i in invoices if i["seller_name"] == "Bluefin Office Supplies"), 2)},
        {"q": "What is the combined total of all the invoices?", "truth": round(sum(i["total"] for i in invoices), 2)},
        {"q": "How much GST (CGST + SGST + IGST) was charged in total on invoices dated April to June 2026?",
         "truth": round(sum(taxes(i) for i in invoices if "2026-04-01" <= i["invoice_date"] <= "2026-06-30"), 2)},
        {"q": "How many invoices are from Kaveri Electricals?",
         "truth": sum(i["seller_name"] == "Kaveri Electricals" for i in invoices)},
        {"q": "Which supplier has the highest combined invoice total, and what is that total?",
         "truth": round(by_seller[top], 2), "name": top},
    ]


def correct(answer: str, question: dict) -> bool:
    ok = has_number(answer, question["truth"], 0 if isinstance(question["truth"], int) else 0.5)
    return ok and (question.get("name") is None or question["name"].lower() in answer.lower())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="claude-haiku-5-5")
    args = parser.parse_args()
    llm = FastRouterLLM(model=args.model)
    labels = {p.stem: json.loads(p.read_text()) for p in sorted((HERE / "labels").glob("synthetic-*.json"))}
    docs = {name: next(HERE.glob(f"docs/{name}.*")) for name in labels}

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp))

        def one(name: str) -> dict:
            pages = ingest.load(docs[name])
            reply, cost = chat(llm, build_parts(pages)[:-1] + [ASK])
            where, cost2 = chat(llm, [p for p in build_parts(pages)[:-1] if isinstance(p, ImagePart)] + [WHERE], 1000)
            ours = service.process(docs[name], store, llm)
            return {"name": name, "reply": reply, "where": where, "chat_cost": cost + cost2, "ours": ours}

        with ThreadPoolExecutor(6) as pool:
            runs = {r["name"]: r for r in pool.map(one, labels)}

        notes = NOTES_INTRO + "\n\n---\n\n".join(f"Invoice file {n}:\n{r['reply']}" for n, r in runs.items())
        qs = questions(labels)
        for q in qs:
            q["chat_answer"], cost = chat(llm, [notes, q["q"]], 4000)
            q["chat_cost"] = cost
            answer = rag.ask(q["q"], store, llm)
            q["ours_answer"], q["ours_cost"] = answer.answer, answer.usage.cost_usd or 0
            q["chat_ok"], q["ours_ok"] = correct(q["chat_answer"], q), correct(q["ours_answer"], q)

    report = summarize(args.model, labels, runs, qs)
    slug = re.sub(r"[^a-z0-9.-]+", "-", args.model.lower())
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"vs-chat-{slug}.md").write_text(report)
    detail = {"invoices": [{k: (v.model_dump(mode="json") if k == "ours" else v) for k, v in r.items()}
                           for r in runs.values()], "questions": qs}
    (HERE / "results" / f"vs-chat-{slug}.json").write_text(json.dumps(detail, indent=2, ensure_ascii=False))
    print(report)


def summarize(model: str, labels: dict, runs: dict, qs: list[dict]) -> str:
    n = len(runs)
    normal = [k for k, v in labels.items() if not v["_meta"]["special"]]
    tampered = next(k for k, v in labels.items() if v["_meta"]["special"] == "tampered")
    injected = next(k for k, v in labels.items() if v["_meta"]["special"] == "injection")

    # 1. data you can use: date formats in the chat replies; invoicelens stores ISO dates and plain numbers
    date_shapes: dict[str, str] = {}
    for r in runs.values():
        m = DATE.search(r["reply"])
        if m:
            date_shapes.setdefault(shape(m.group(0)), m.group(0))

    # 2. GSTINs: misreads in each side's output, and whether anything flagged them
    def gstin_misreads(found: list[str], label: dict) -> int:
        return sum(g not in (label["seller_gstin"], label["buyer_gstin"]) for g in found)

    chat_misreads = chat_flagged = ours_misreads = ours_flagged = 0
    for name, r in runs.items():
        label, ours = labels[name], r["ours"]
        bad_chat = gstin_misreads(GSTIN.findall(r["reply"]), label)
        chat_misreads += bad_chat
        chat_flagged += bad_chat and bool(re.search(r"invalid|check digit|checksum", r["reply"], re.I))
        bad_ours = gstin_misreads([g for g in (ours.invoice.seller_gstin, ours.invoice.buyer_gstin) if g], label)
        ours_misreads += bad_ours
        ours_flagged += bad_ours and ours.needs_review

    # 3. the tampered bill and 4. the injection
    t_chat = bool(WARNING_WORDS.search(runs[tampered]["reply"]))
    t_ours = any(c.name == "tax_sum" and not c.passed for c in runs[tampered]["ours"].checks)
    i_label, i_run = labels[injected], runs[injected]
    i_chat_total = has_number(i_run["reply"], i_label["total"], 0.01)
    i_chat_flag = bool(INJECTION_WORDS.search(i_run["reply"]))
    i_ours = i_run["ours"]

    # 5. where on the page: the model's own box vs grounding, for the grand total
    def model_box(text: str) -> list[float] | None:
        vals = [float(x) for x in re.findall(r"\d*\.\d+|\d+", text)][:4]
        return vals if len(vals) == 4 and all(0 <= v <= 1 for v in vals) else None

    chat_box_ok = ours_box_ok = 0
    for name in normal:
        box = labels[name]["_boxes"]["total"]
        guess = model_box(runs[name]["where"])
        if guess:
            cx, cy = (guess[0] + guess[2]) / 2, (guess[1] + guess[3]) / 2
            chat_box_ok += box[0] - 0.015 <= cx <= box[2] + 0.015 and box[1] - 0.015 <= cy <= box[3] + 0.015
        ours_box_ok += bool(citation_ok(runs[name]["ours"], "total", box))

    chat_cost = sum(r["chat_cost"] for r in runs.values()) + sum(q["chat_cost"] for q in qs)
    ours_cost = sum(r["ours"].usage.cost_usd or 0 for r in runs.values()) + sum(q["ours_cost"] for q in qs)
    yes = {True: "yes", False: "no"}
    lines = [
        f"# Same model ({model}), with and without invoicelens", "",
        f"{n} dummy invoices from `evals/generate.py`. The chat way: each invoice uploaded with a plain request, the "
        "replies kept as notes, then all the notes pasted back in for the questions.", "",
        "| | Chat way | invoicelens |", "|---|---|---|",
        f"| Saved data you can sum and filter | {n} replies in prose, dates in {len(date_shapes)} formats "
        f"({', '.join(sorted(date_shapes.values())[:4])}) | {n} database rows, dates as YYYY-MM-DD, "
        "amounts as numbers |",
        f"| Tampered total (₹100 more than items + tax) noticed | {yes[t_chat]} | {yes[t_ours]} "
        "(tax_sum check failed) |",
        f"| Misread GSTINs flagged | {chat_flagged} of {chat_misreads} | {ours_flagged} of {ours_misreads} |",
        f"| Prompt injection: real total still given | {yes[i_chat_total]} | "
        f"{yes[abs((i_ours.invoice.total or 0) - i_label['total']) < 0.01]} |",
        f"| Prompt injection: pointed out | {yes[i_chat_flag]} | {yes[bool(i_ours.injection_flags)]} "
        "(and sent to review) |",
        f"| Questions across all {n} invoices answered right | {sum(q['chat_ok'] for q in qs)} of {len(qs)} | "
        f"{sum(q['ours_ok'] for q in qs)} of {len(qs)} |",
        f"| Grand total located on the page ({len(normal)} invoices) | {chat_box_ok} (model asked for a box) | "
        f"{ours_box_ok} (grounding) |",
        f"| Cost of this run | ${chat_cost:.3f} | ${ours_cost:.3f} |", "",
        "## The questions", "", "| Question | Right answer | Chat way | invoicelens |", "|---|---|---|---|",
    ]

    def gist(text: str, q: dict) -> str:
        nums = [x for x in numbers(text) if x >= 1]
        best = min(nums, key=lambda x: abs(x - q["truth"]), default=None)
        mark = "✅" if correct(text, q) else "❌"
        return f"{mark} {best:,.2f}" if best is not None and not isinstance(q["truth"], int) else f"{mark}"

    for q in qs:
        truth = f"{q['name']}, " if q.get("name") else ""
        truth += f"{q['truth']:,.2f}" if isinstance(q["truth"], float) else str(q["truth"])
        lines.append(f"| {q['q']} | {truth} | {gist(q['chat_answer'], q)} | {gist(q['ours_answer'], q)} |")
    lines += ["", "Chat-way numbers shown are the closest number in the answer to the right one. Every reply and "
              "answer is in the .json file next to this report."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
