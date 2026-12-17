"""MCP server: invoicelens as tools for Claude Desktop, Claude Code or any MCP client.

    invoicelens mcp        # speaks MCP over stdio

Add it to Claude Code with:
    claude mcp add invoicelens -e FASTROUTER_API_KEY=... -- uv --directory /path/to/invoicelens run invoicelens mcp
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import guardrails, ingest, rag, service
from .providers import LLM, get_llm
from .store import Store

INSTRUCTIONS = """Tools for invoices. extract_invoice reads an invoice file (PDF or image) and stores it; \
ask_invoices answers questions across all stored invoices with sources; search_invoices finds passages; \
list_invoices and review_queue show what is stored and what needs a human check. Values marked low confidence \
or invoices with needs_review=true should be confirmed by a person before anyone acts on them."""


def build_server(store: Store | None = None, llm: LLM | None = None) -> MCPServer:
    server = MCPServer("invoicelens", instructions=INSTRUCTIONS)
    state: dict[str, Any] = {"store": store, "llm": llm}

    def _store() -> Store:
        if state["store"] is None:
            state["store"] = Store()
        return state["store"]

    def _llm() -> LLM:
        if state["llm"] is None:
            state["llm"] = get_llm()
        return state["llm"]

    @server.tool(structured_output=True)
    def extract_invoice(path: str) -> dict[str, Any]:
        """Extract an invoice (PDF, PNG, JPG, TIFF or WebP at a local path) and store it. Returns the fields,
        the confidence of each, failed checks, and whether it needs human review."""
        file = Path(path).expanduser()
        if not file.is_file():
            return {"error": f"no such file: {path}"}
        if file.suffix.lower() not in ingest.SUPPORTED_SUFFIXES:
            return {"error": f"unsupported file type {file.suffix}"}
        try:
            result = service.process(file, _store(), _llm())
        except (guardrails.InputRejected, ingest.UnsupportedFile) as e:
            return {"error": str(e)}
        return {"document_id": result.document_id, "invoice": result.invoice.model_dump(),
                "confidence": result.confidence, "needs_review": result.needs_review,
                "review_reasons": result.review_reasons,
                "failed_checks": [c.model_dump() for c in result.checks if not c.passed]}

    @server.tool(structured_output=True)
    def ask_invoices(question: str) -> dict[str, Any]:
        """Answer a question about the stored invoices ("how much did we pay Acme in March?"), citing sources."""
        try:
            answer = rag.ask(question, _store(), _llm())
        except ValueError as e:
            return {"error": str(e)}
        return answer.model_dump(exclude={"usage"})

    @server.tool()
    def search_invoices(query: str, limit: int = 5) -> list[dict]:
        """Hybrid keyword + semantic search over the text of stored invoices."""
        chunks = rag.hybrid_search(_store(), _llm(), query, k=max(1, min(limit, 20)))
        return [{"document_id": c.doc_id, "page": c.page, "kind": c.kind, "text": c.text} for c in chunks]

    @server.tool()
    def list_invoices() -> list[dict]:
        """Every stored invoice: id, number, date, seller, total and review status."""
        return _store().list_documents()

    @server.tool()
    def review_queue() -> list[dict]:
        """Invoices waiting for a human to check them."""
        return _store().list_documents(needs_review=True)

    return server


def main() -> None:
    server = build_server()
    guardrails.quiet_http_logs()
    server.run("stdio")
