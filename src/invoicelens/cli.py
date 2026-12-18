"""invoicelens pages | extract | ask | list | review | export | serve | mcp"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import corrections, guardrails, ingest, pipeline, rag, service
from . import export as exporting
from .providers import ModelError, get_llm
from .store import Store, to_json


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invoicelens", description="Invoice extraction with citations and RAG.")
    sub = parser.add_subparsers(dest="command", required=True)

    pages = sub.add_parser("pages", help="show what ingest sees: pages, image sizes, words")
    pages.add_argument("file", type=Path)

    extract = sub.add_parser("extract", help="extract an invoice as JSON (and store it for `ask`)")
    extract.add_argument("file", type=Path)
    extract.add_argument("--model", help="model id (default: $INVOICELENS_MODEL or claude-opus-5-5)")
    extract.add_argument("--no-store", action="store_true", help="don't store the result")
    extract.add_argument("--out", type=Path, help="write the JSON here instead of printing it")

    ask = sub.add_parser("ask", help="ask a question about the stored invoices")
    ask.add_argument("question")

    sub.add_parser("list", help="list stored invoices")
    sub.add_parser("review", help="list invoices waiting for review")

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
        print(f"invoicelens: {e}", file=sys.stderr)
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
            result = pipeline.extract(args.file, model=args.model)
        else:
            result = service.process(args.file, Store(), get_llm(args.model))
        text = result.model_dump_json(indent=2)
        if args.out:
            args.out.write_text(text)
        else:
            print(text)
        if result.needs_review:
            print("needs review:\n  " + "\n  ".join(result.review_reasons), file=sys.stderr)
    elif args.command == "ask":
        answer = rag.ask(args.question, Store(), get_llm())
        print(answer.answer)
        for s in answer.sources:
            print(f"  [{s.id}] document {s.document_id}" + (f", page {s.page}" if s.page else ""))
    elif args.command in ("list", "review"):
        print(to_json(Store().list_documents(needs_review=True if args.command == "review" else None)))
    elif args.command == "correct":
        store = Store()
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
        if not Store().set_review(args.document_id, "rejected" if args.reject else "approved"):
            raise ValueError(f"no document {args.document_id}")
        print("rejected" if args.reject else "approved", args.document_id)
    elif args.command == "corrections":
        store = Store()
        print(to_json(corrections.summary(store)))
        if args.export_labels:
            written, skipped = corrections.export_labels(store, args.export_labels)
            print(f"wrote {written} labeled invoices to {args.export_labels}", file=sys.stderr)
            for reason in skipped:
                print(f"  skipped {reason}", file=sys.stderr)
    elif args.command == "export":
        out = exporting.export(Store(), args.format, args.date_from, args.date_to, args.include_pending,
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

        uvicorn.run("invoicelens.server:create_app", factory=True, host=args.host, port=args.port)
    elif args.command == "mcp":
        from .mcp_server import main as mcp_main

        mcp_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
