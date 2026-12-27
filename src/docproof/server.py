"""HTTP API and the demo page.

    docproof serve             # http://127.0.0.1:8000

Routes: POST /api/extract (upload; ?doc_type=invoice|bank_statement|other to skip detection), GET /api/documents,
GET /api/documents/{id}, GET /api/documents/{id}/pages/{n}, PATCH /api/documents/{id} (correct values),
GET /api/documents/{id}/corrections, GET /api/corrections, POST /api/ask (optionally limited to document_ids),
GET /api/review, POST /api/documents/{id}/review, GET /api/export, GET /api/fields/templates, POST /api/fields,
GET /api/fields/{set}, GET /api/fields/{set}/export, GET /api/stats. If DOCPROOF_API_KEY is set, every /api route
needs "Authorization: Bearer <key>". It listens on 127.0.0.1 unless told otherwise.
"""

from __future__ import annotations

import hmac
import os
import tempfile
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field, ValidationError

from . import corrections, guardrails, ingest, rag, service
from . import export as exporting
from . import fields as custom
from .models import DocType, ExtractionResult
from .providers import LLM, ModelError, get_llm
from .store import Store, open_store


class AskRequest(BaseModel):
    question: str
    document_ids: list[str] | None = Field(None, max_length=50, description="limit the answer to these documents")
    drop_unverified: bool = False


class FieldsRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=100)
    template: str | None = Field(None, description="a template name, or give fields")
    fields: list[custom.FieldSpec] | None = Field(None, max_length=custom.MAX_FIELDS)
    name: str | None = Field(None, description="what to call a set of your own fields (default: custom)")


class ReviewRequest(BaseModel):
    status: Literal["approved", "rejected", "pending"]


class CorrectionRequest(BaseModel):
    changes: dict[str, str | float | None] = Field(description='{"total": 1575, "line_items[0].amount": "500"}')
    note: str | None = Field(None, max_length=500)


def create_app(store: Store | None = None, llm_factory: Callable[[], LLM] | None = None) -> FastAPI:
    store = store or open_store()
    make_llm = llm_factory or get_llm
    app = FastAPI(title="docproof", description="Answers and data from any document, each proven on the page")

    def require_key(request: Request) -> None:
        key = os.environ.get("DOCPROOF_API_KEY")
        if not key:
            return
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), key.encode()):
            raise HTTPException(401, "missing or wrong API key", headers={"WWW-Authenticate": "Bearer"})

    auth = [Depends(require_key)]

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index() -> str:
        return resources.files("docproof").joinpath("static/index.html").read_text()

    @app.post("/api/extract", dependencies=auth)
    async def extract(file: Annotated[UploadFile, File()], doc_type: DocType | None = None) -> ExtractionResult:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in ingest.SUPPORTED_SUFFIXES:
            raise HTTPException(415, f"expected one of {sorted(ingest.SUPPORTED_SUFFIXES)}")
        data = await file.read(guardrails.MAX_FILE_BYTES + 1)
        if len(data) > guardrails.MAX_FILE_BYTES:
            raise HTTPException(413, "file too large")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"upload{suffix}"
            path.write_bytes(data)
            try:
                return await run_in_threadpool(service.process, path, store, make_llm(), Path(file.filename).name,
                                               doc_type)
            except guardrails.InputRejected as e:
                raise HTTPException(422, str(e)) from e
            except ingest.UnsupportedFile as e:
                raise HTTPException(415, str(e)) from e
            except ModelError as e:
                raise HTTPException(502, f"model error: {e}") from e

    @app.get("/api/documents", dependencies=auth)
    def documents(doc_type: DocType | None = None) -> list[dict]:
        return store.list_documents(doc_type=doc_type)

    @app.get("/api/documents/{doc_id}", dependencies=auth)
    def document(doc_id: str) -> ExtractionResult:
        result = store.get(doc_id)
        if result is None:
            raise HTTPException(404, "no such document")
        return result

    @app.get("/api/documents/{doc_id}/pages/{page}", dependencies=auth)
    def page_image(doc_id: str, page: int) -> FileResponse:
        path = store.page_image(doc_id, page)
        if path is None:
            raise HTTPException(404, "no such page")
        return FileResponse(path, media_type="image/png")

    @app.patch("/api/documents/{doc_id}", dependencies=auth)
    def correct(doc_id: str, body: CorrectionRequest) -> ExtractionResult:
        if store.document_info(doc_id) is None:
            raise HTTPException(404, "no such document")
        try:
            llm = make_llm()
        except Exception:  # no key: still correct, the rebuilt chunks just get no embeddings
            llm = None
        try:
            return corrections.correct(store, doc_id, body.changes, llm, body.note)
        except corrections.CorrectionError as e:
            raise HTTPException(422, str(e)) from e

    @app.get("/api/documents/{doc_id}/corrections", dependencies=auth)
    def document_corrections(doc_id: str) -> list[dict]:
        return store.corrections(doc_id)

    @app.get("/api/corrections", dependencies=auth)
    def corrections_summary() -> dict:
        return corrections.summary(store)

    @app.post("/api/documents/{doc_id}/review", dependencies=auth)
    def review(doc_id: str, body: ReviewRequest) -> dict:
        if not store.set_review(doc_id, body.status):
            raise HTTPException(404, "no such document")
        return {"id": doc_id, "review_status": body.status}

    @app.get("/api/review", dependencies=auth)
    def review_queue() -> list[dict]:
        return store.list_documents(needs_review=True)

    @app.post("/api/ask", dependencies=auth)
    async def ask(body: AskRequest) -> rag.Answer:
        try:
            return await run_in_threadpool(rag.ask, body.question, store, make_llm(), 6, body.document_ids,
                                           body.drop_unverified)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except ModelError as e:
            raise HTTPException(502, f"model error: {e}") from e

    @app.get("/api/export", dependencies=auth)
    def export(format: str = "xlsx", date_from: str | None = None, date_to: str | None = None,
               include_pending: bool | None = None) -> Response:
        try:
            out = exporting.export(store, format, date_from, date_to, include_pending)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return Response(out.data, media_type=out.media_type, headers={
            "Content-Disposition": f'attachment; filename="{out.filename}"',
            "X-Exported-Count": str(out.count), "X-Skipped-Count": str(len(out.skipped))})

    @app.get("/api/fields/templates", dependencies=auth)
    def field_templates() -> dict[str, custom.FieldSet]:
        return custom.TEMPLATES

    @app.post("/api/fields", dependencies=auth)
    async def extract_fields(body: FieldsRequest) -> list[custom.FieldResult | dict]:
        try:
            field_set = custom.resolve(body.name, body.fields) if body.fields else custom.resolve(body.template)
        except (ValueError, ValidationError) as e:
            raise HTTPException(422, str(e)) from e
        missing = [d for d in body.document_ids if store.document_info(d) is None]
        if missing:
            raise HTTPException(404, f"no such documents: {', '.join(missing[:5])}")
        results = await run_in_threadpool(custom.extract_many, store, body.document_ids, field_set, make_llm())
        return [r if isinstance(r, custom.FieldResult) else {"error": r} for r in results]

    @app.get("/api/fields/{field_set}", dependencies=auth)
    def field_values(field_set: str, document_id: str | None = None) -> list[dict]:
        rows = store.field_values(field_set, [document_id] if document_id else None)
        return [{k: (v.model_dump() if k == "bbox" and v else v) for k, v in r.items() if k != "value_json"}
                for r in rows]

    @app.get("/api/fields/{field_set}/export", dependencies=auth)
    def field_export(field_set: str, format: str = "xlsx") -> Response:
        try:
            data, filename, media_type = custom.export_table(store, field_set, format)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return Response(data, media_type=media_type,
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/api/stats", dependencies=auth)
    def stats() -> dict:
        return store.stats()

    return app
