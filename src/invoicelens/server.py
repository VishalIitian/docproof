"""HTTP API: POST /extract with a file, get an ExtractionResult back.

Run with `invoicelens serve`. It listens on 127.0.0.1 only; before exposing it, add authentication and rate limits.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from . import ingest, pipeline
from .models import ExtractionResult

MAX_UPLOAD_BYTES = 20 * 1024 * 1024

app = FastAPI(title="invoicelens")


@app.post("/extract")
async def extract(file: Annotated[UploadFile, File()]) -> ExtractionResult:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ingest.SUPPORTED_SUFFIXES:
        raise HTTPException(415, f"expected one of {sorted(ingest.SUPPORTED_SUFFIXES)}")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file too large")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"upload{suffix}"
        path.write_bytes(data)
        try:
            return await run_in_threadpool(pipeline.extract, path)
        except NotImplementedError as e:
            raise HTTPException(501, str(e)) from e
