"""docproof pages | extract | ask | fields | list | review | correct | approve | corrections | export | serve | mcp"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import corrections, guardrails, ingest, pipeline, rag, service
from . import export as exporting
from . import fields as custom
from .models import DOC_TYPES
from .providers import ModelError, get_llm
from .store import open_store, to_json


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="docproof", description="Answers and data from any document (PDF, scan "
                                     "or photo), each proven on the page.")
    sub = parser.add_subparsers(dest="command", required=True)

    pages = sub.add_parser("pages", help="show what ingest sees: pages, image sizes, words")
    pages.add_argument("file", type=Path)

    extract = sub.add_parser("extract", help="read a document into JSON (and store it for `ask` and `fields`)")
    extract.add_argument("file", type=Path)
    extract.add_argument("--type", dest="doc_type", choices=DOC_TYPES,
                         help="skip detection: invoice, bank_statement or other")
    extract.add_argument("--model", help="model id (default: $DOCPROOF_MODEL or claude-opus-5-5)")
    extract.add_argument("--no-store", action="store_true", help="don't store the result")
    extract.add_argument("--out", type=Path, help="write the JSON here instead of printing it")

    ask = sub.add_parser("ask", help="ask a question about the stored documents; every claim is checked on the page")
    ask.add_argument("question")
    ask.add_argument("--doc", action="append", dest="doc_ids", metavar="DOCUMENT_ID",
                     help="only these documents (repeat for several)")
    ask.add_argument("--strict", action="store_true", help="leave claims that weren't proven out of the answer")
    ask.add_argument("--json", action="store_true", help="print the full answer as JSON")

    fld = sub.add_parser("fields", help="pull chosen fields out of stored documents into a table")
    fsub = fld.add_subparsers(dest="fields_command", required=True)
    fsub.add_parser("templates", help="list the field templates")
    fx = fsub.add_parser("extract", help="extract a template's fields, or your own, from stored documents")
    fx.add_argument("template", nargs="?", help="a template name (see `docproof fields templates`)")
    fx.add_argument("document_ids", nargs="*", metavar="DOCUMENT_ID")
    fx.add_argument("--field", action="append", default=[], metavar="NAME:TYPE:DESCRIPTION",
                    help="your own field, e.g. 'rent:money:monthly rent'; types: text, number, money, date, boolean")
    fx.add_argument("--name", help="what to call your own set of fields (default: custom)")
    fx.add_argument("--all", action="store_true", help="every stored document that isn't an invoice or statement")
    fe = fsub.add_parser("export", help="write a field set's table: one row per document")
    fe.add_argument("field_set")
    fe.add_argument("--out", type=Path, required=True)
    fe.add_argument("--format", choices=("xlsx", "csv"), default="xlsx")

    lst = sub.add_parser("list", help="list stored documents")
    lst.add_argument("--type", dest="doc_type", choices=DOC_TYPES)
    sub.add_parser("review", help="list documents waiting for review")

    corr = sub.add_parser("correct", help="fix values in a stored invoice (it then needs approving again)")
    corr.add_argument("document_id")
    corr.add_argument("changes", nargs="+", metavar="PATH=VALUE",
                      help='e.g. total=1575 seller_gstin=27AAPFU0939F1ZV "line_items[0].amount=500"; '
                      "an empty value clears the field")
    corr.add_argument("--note", help="why, for the audit trail")
    approve = sub.add_parser("approve", help="approve (or --reject) an invoice after review")
    approve.add_argument("document_id")
    approve.add_argument("--reject", action="store_true")
    hist = sub.add_parser("corrections", help="what people corrected and how often the model was right")
    hist.add_argument("--export-labels", type=Path, metavar="DIR",
                      help="write approved invoices as an eval set (DIR/docs, DIR/labels); keep DIR out of git, "
                      "e.g. evals/real, then run evals/run_eval.py --set DIR")

    exp = sub.add_parser("export", help="export stored invoices to Excel, CSV or Tally XML",
                         description="Rejected invoices are never exported. Excel and CSV include invoices still "
                         "waiting for review (see the Review status column); Tally only takes checked or approved "
                         "invoices that balance, unless --include-pending.")
    exp.add_argument("--format", choices=exporting.FORMATS, default="xlsx")
    exp.add_argument("--out", type=Path, required=True)
    exp.add_argument("--from", dest="date_from", metavar="YYYY-MM-DD", help="invoice date from (inclusive)")
    exp.add_argument("--to", dest="date_to", metavar="YYYY-MM-DD", help="invoice date to (inclusive)")
    exp.add_argument("--include-pending", action="store_true", default=None,
                     help="Tally: also export invoices still waiting for review")
    exp.add_argument("--ledger", action="append", default=[], metavar="ROLE=NAME",
                     help="Tally ledger names, e.g. --ledger purchase='Purchase @ 18%%' (roles: purchase, cgst, sgst, "
                     "igst, round_off, supplier_group)")
    exp.add_argument("--company", help="Tally company to import into (default: the one open in Tally)")

    serve = sub.add_parser("serve", help="run the web page and HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    sub.add_parser("mcp", help="run the MCP server over stdio")

    args = parser.parse_args(argv)
    guardrails.quiet_http_logs()
    try:
        return _run(args)
    except (ingest.UnsupportedFile, guardrails.InputRejected, FileNotFoundError, ModelError, ValueError) as e:
        print(f"docproof: {e}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace) -> int:
    if args.command == "pages":
        for page in ingest.load(args.file):
            w, h = page.image.size
            print(f"page {page.number}: {w}x{h} px, {len(page.words)} words ({page.words_source})")
            if page.words:
                print("  " + " ".join(x.text for x in page.words[:20]) + (" ..." if len(page.words) > 20 else ""))
    elif args.command == "extract":
        if args.no_store:
            result = pipeline.extract(args.file, model=args.model, doc_type=args.doc_type)
        else:
            result = service.process(args.file, open_store(), get_llm(args.model), doc_type=args.doc_type)
        text = result.model_dump_json(indent=2)
        if args.out:
            args.out.write_text(text)
        else:
            print(text)
        if result.needs_review:
            print("needs review:\n  " + "\n  ".join(result.review_reasons), file=sys.stderr)
    elif args.command == "ask":
        answer = rag.ask(args.question, open_store(), get_llm(), doc_ids=args.doc_ids, drop_unverified=args.strict)
        if args.json:
            print(answer.model_dump_json(indent=2))
        else:
            _print_answer(answer, args.strict)
    elif args.command == "fields":
        _fields(args)
    elif args.command == "list":
        print(to_json(open_store().list_documents(doc_type=args.doc_type)))
    elif args.command == "review":
        print(to_json(open_store().list_documents(needs_review=True)))
    elif args.command == "correct":
        store = open_store()
        try:
            llm = get_llm()
        except Exception:  # no key: the correction still works, its chunks just get no embeddings
            llm = None
        before = store.get(args.document_id)
        if before is None:
            raise ValueError(f"no document {args.document_id}")
        result = corrections.correct(store, args.document_id, corrections.parse_pairs(args.changes), llm, args.note)
        changed = [c for c in store.corrections(args.document_id) if c["path"] in result.corrected]
        print(to_json({"review_status": result.review_status, "corrected": result.corrected,
                       "review_reasons": result.review_reasons,
                       "history": [{k: c[k] for k in ("path", "old_value", "new_value", "note")} for c in changed]}))
    elif args.command == "approve":
        if not open_store().set_review(args.document_id, "rejected" if args.reject else "approved"):
            raise ValueError(f"no document {args.document_id}")
        print("rejected" if args.reject else "approved", args.document_id)
    elif args.command == "corrections":
        store = open_store()
        print(to_json(corrections.summary(store)))
        if args.export_labels:
            written, skipped = corrections.export_labels(store, args.export_labels)
            print(f"wrote {written} labeled invoices to {args.export_labels}", file=sys.stderr)
            for reason in skipped:
                print(f"  skipped {reason}", file=sys.stderr)
    elif args.command == "export":
        out = exporting.export(open_store(), args.format, args.date_from, args.date_to, args.include_pending,
                               exporting.TallyLedgers.from_pairs(args.ledger), args.company)
        args.out.write_bytes(out.data)
        what = "suppliers" if args.format == "tally-ledgers" else "invoices"
        print(f"wrote {out.count} {what} to {args.out}", file=sys.stderr)
        for reason in out.skipped:
            print(f"  skipped {reason}", file=sys.stderr)
        if args.format == "tally":
            print("Import the suppliers first (--format tally-ledgers), and try it in a test company before your "
                  "real books.", file=sys.stderr)
    elif args.command == "serve":
        import uvicorn

        uvicorn.run("docproof.server:create_app", factory=True, host=args.host, port=args.port)
    elif args.command == "mcp":
        from .mcp_server import main as mcp_main

        mcp_main()
    return 0


MARKS = {"verified": "✓ verified", "computed": "✓ computed", "extracted": "✓ from checked fields", "weak": "~ weak",
         "unverified": "✗ not proven", "note": "· note"}


def _print_answer(answer: rag.Answer, strict: bool) -> None:
    for claim in answer.claims:
        if strict and claim.status not in rag.SUPPORTED:
            continue
        where = ", ".join(dict.fromkeys(f"{e.source} p{e.page}" if e.page else e.source for e in claim.evidence))
        print(f"{claim.text}\n    {MARKS[claim.status]}" + (f" ({where})" if where else ""))
        for problem in claim.problems:
            print(f"    - {problem}")
    if not answer.claims:
        print(answer.answer)
    if answer.computed is not None:
        print("computed in code: " + ", ".join(f"{k}={v}" for k, v in answer.computed.items()
                                               if not isinstance(v, list | dict)))
    unproven = [c for c in answer.claims if c.status not in rag.SUPPORTED]
    if not answer.found:
        print("\nNot found in the documents.")
    elif answer.verified:
        print("\nVerified: every claim's quote is on the page, and its numbers are in the quote.")
    else:
        print(f"\nNot fully verified: {len(unproven)} of {len(answer.claims)} claims could not be proven"
              + (" (left out above)." if strict else "."))


def _fields(args: argparse.Namespace) -> None:
    store = open_store()
    if args.fields_command == "templates":
        for name, fs in custom.TEMPLATES.items():
            print(f"{name}: {fs.description}\n  " + "\n  ".join(f"{f.name} ({f.type}): {f.description}"
                                                               for f in fs.fields))
        return
    if args.fields_command == "export":
        data, filename, _ = custom.export_table(store, args.field_set, args.format)
        args.out.write_bytes(data)
        print(f"wrote {args.out}", file=sys.stderr)
        return
    specs = [_field_spec(f) for f in args.field]
    doc_ids = list(args.document_ids)
    if specs and args.template:  # no template with --field: the first word was a document id
        doc_ids.insert(0, args.template)
    field_set = custom.resolve(args.name, specs) if specs else custom.resolve(args.template)
    if args.all:
        doc_ids += [d["id"] for d in store.list_documents(doc_type="other") if d["review_status"] != "rejected"]
    if not doc_ids:
        raise ValueError("give document ids, or --all")
    results = custom.extract_many(store, list(dict.fromkeys(doc_ids)), field_set, get_llm())
    for r in results:
        if isinstance(r, str):
            print(f"failed: {r}", file=sys.stderr)
            continue
        print(f"{r.document_id}:")
        for v in r.values:
            print(f"  {v.name}: {v.value!r}  [{v.status}]" + (f" {v.problem}" if v.problem else ""))
    print(f"\nexport the table with: docproof fields export {field_set.name} --out {field_set.name}.xlsx",
          file=sys.stderr)


def _field_spec(text: str) -> custom.FieldSpec:
    name, _, rest = text.partition(":")
    kind, _, description = rest.partition(":")
    return custom.FieldSpec(name=name.strip(), type=(kind.strip() or "text"), description=description.strip())


if __name__ == "__main__":
    sys.exit(main())
