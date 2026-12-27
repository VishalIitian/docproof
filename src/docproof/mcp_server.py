"""MCP server: docproof as tools for Claude Desktop, Claude Code or any MCP client.

    docproof mcp        # speaks MCP over stdio

Add it to Claude Code with:
    claude mcp add docproof -e FASTROUTER_API_KEY=... -- uv --directory /path/to/docproof run docproof mcp
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import fields, guardrails, ingest, rag, service
from .models import DOC_TYPES
from .providers import LLM, get_llm
from .store import Store, open_store

INSTRUCTIONS = """Tools for documents (PDFs, scans, photos): invoices, bank statements, agreements, letters, policies. \
extract_document reads a file and stores it; ask_documents answers a question across stored documents (or chosen \
ones), and every claim in the answer comes back with a status: verified means its quote was found on the page and \
its numbers are in the quote; treat weak or unverified claims as unconfirmed. extract_fields pulls chosen fields \
from documents into a table, each value verified or not. Documents with needs_review=true, or values marked low \
confidence or unverified, should be confirmed by a person before anyone acts on them."""


def build_server(store: Store | None = None, llm: LLM | None = None) -> MCPServer:
    server = MCPServer("docproof", instructions=INSTRUCTIONS)
    state: dict[str, Any] = {"store": store, "llm": llm}

    def _store() -> Store:
        if state["store"] is None:
            state["store"] = open_store()
        return state["store"]

    def _llm() -> LLM:
        if state["llm"] is None:
            state["llm"] = get_llm()
        return state["llm"]

    @server.tool(structured_output=True)
    def extract_document(path: str, doc_type: str | None = None) -> dict[str, Any]:
        """Read a document (PDF, PNG, JPG, TIFF or WebP at a local path) and store it. doc_type: invoice,
        bank_statement or other, or leave it out to detect it. Returns the type, title, summary, the extracted
        fields or key facts with the confidence of each, failed checks, and whether it needs human review."""
        file = Path(path).expanduser()
        if not file.is_file():
            return {"error": f"no such file: {path}"}
        if file.suffix.lower() not in ingest.SUPPORTED_SUFFIXES:
            return {"error": f"unsupported file type {file.suffix}"}
        if doc_type is not None and doc_type not in DOC_TYPES:
            return {"error": f"doc_type must be one of {', '.join(DOC_TYPES)}"}
        try:
            result = service.process(file, _store(), _llm(), doc_type=doc_type)  # type: ignore[arg-type]
        except (guardrails.InputRejected, ingest.UnsupportedFile) as e:
            return {"error": str(e)}
        data = result.data
        return {"document_id": result.document_id, "doc_type": result.doc_type, "title": result.title,
                "summary": result.summary, "data": data.model_dump() if data is not None else None,
                "key_facts": [f.model_dump(exclude={"page"}) for f in result.key_facts],
                "confidence": result.confidence, "needs_review": result.needs_review,
                "review_reasons": result.review_reasons,
                "failed_checks": [c.model_dump() for c in result.checks if not c.passed]}

    @server.tool(structured_output=True)
    def ask_documents(question: str, document_ids: list[str] | None = None) -> dict[str, Any]:
        """Answer a question about stored documents ("how much did we pay Acme in March?", "when can the tenant
        leave?"), from all of them or only document_ids. Each claim comes back with its status and quotes."""
        try:
            answer = rag.ask(question, _store(), _llm(), doc_ids=document_ids)
        except ValueError as e:
            return {"error": str(e)}
        return {"answer": answer.answer, "found": answer.found, "verified": answer.verified,
                "claims": [{"text": c.text, "status": c.status, "problems": c.problems,
                            "quotes": [{"document_id": e.document_id, "page": e.page, "quote": e.quote,
                                        "status": e.status} for e in c.evidence]} for c in answer.claims],
                "computed": answer.computed}

    @server.tool(structured_output=True)
    def extract_fields(document_ids: list[str], template: str | None = None,
                       fields_wanted: list[dict] | None = None) -> dict[str, Any]:
        """Pull fields out of stored documents. Use a template (see list_field_templates) or your own fields:
        [{"name": "monthly_rent", "type": "money", "description": "rent per month"}]; types are text, number,
        money, date and boolean. Each value comes back verified (its quote is on the page and contains it), weak,
        unverified or missing."""
        try:
            specs = [fields.FieldSpec.model_validate(f) for f in fields_wanted] if fields_wanted else None
            field_set = fields.resolve(None, specs) if specs else fields.resolve(template)
        except ValueError as e:
            return {"error": str(e)}
        results = fields.extract_many(_store(), document_ids, field_set, _llm())
        return {"field_set": field_set.name, "documents": [
            {"error": r} if isinstance(r, str) else
            {"document_id": r.document_id, "needs_checking": r.needs_checking,
             "values": {v.name: {"value": v.value, "status": v.status, "quote": v.quote, "page": v.page,
                                 "problem": v.problem} for v in r.values}} for r in results]}

    @server.tool()
    def list_field_templates() -> dict[str, list[str]]:
        """Field templates for extract_fields, with their field names."""
        return {name: [f.name for f in fs.fields] for name, fs in fields.TEMPLATES.items()}

    @server.tool()
    def search_documents(query: str, limit: int = 5) -> list[dict]:
        """Hybrid keyword + semantic search over the text of stored documents."""
        chunks = rag.hybrid_search(_store(), _llm(), query, k=max(1, min(limit, 20)))
        return [{"document_id": c.doc_id, "page": c.page, "kind": c.kind, "text": c.text} for c in chunks]

    @server.tool()
    def list_documents(doc_type: str | None = None) -> list[dict]:
        """Every stored document: id, type, title, review status (and number, date, seller, total for invoices)."""
        return _store().list_documents(doc_type=doc_type)

    @server.tool()
    def review_queue() -> list[dict]:
        """Documents waiting for a human to check them."""
        return _store().list_documents(needs_review=True)

    return server


def main() -> None:
    server = build_server()
    guardrails.quiet_http_logs()
    server.run("stdio")
