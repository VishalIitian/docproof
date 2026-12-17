"""invoicelens pages | extract | serve"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import ingest, pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invoicelens", description="Extract invoice fields with page citations.")
    sub = parser.add_subparsers(dest="command", required=True)

    pages = sub.add_parser("pages", help="show what ingest sees: pages, image sizes, words")
    pages.add_argument("file", type=Path)

    extract = sub.add_parser("extract", help="extract the invoice as JSON")
    extract.add_argument("file", type=Path)
    extract.add_argument("--model", help="model id (default: $INVOICELENS_MODEL or claude-opus-5-5)")
    extract.add_argument("--out", type=Path, help="write the JSON here instead of printing it")

    serve = sub.add_parser("serve", help="run the HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    try:
        if args.command == "pages":
            return _pages(args.file)
        if args.command == "extract":
            return _extract(args.file, args.model, args.out)
        if args.command == "serve":
            import uvicorn

            uvicorn.run("invoicelens.server:app", host=args.host, port=args.port)
            return 0
    except (ingest.UnsupportedFile, FileNotFoundError, NotImplementedError) as e:
        print(f"invoicelens: {e}", file=sys.stderr)
        return 1
    return 0


def _pages(path: Path) -> int:
    for page in ingest.load(path):
        w, h = page.image.size
        print(f"page {page.number}: {w}x{h} px, {len(page.words)} words ({page.words_source})")
        if page.words:
            print("  " + " ".join(word.text for word in page.words[:20]) + (" ..." if len(page.words) > 20 else ""))
    return 0


def _extract(path: Path, model: str | None, out: Path | None) -> int:
    result = pipeline.extract(path, model=model)
    text = result.model_dump_json(indent=2)
    if out:
        out.write_text(text)
    else:
        print(text)
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
