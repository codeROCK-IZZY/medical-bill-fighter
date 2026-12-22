"""HTTP API and web app. Bills are read in memory and never stored or logged."""

from __future__ import annotations

import base64
import binascii
import os
import time
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from itemize import checks, ocr, rights
from itemize.read import ReadError, read_bytes, read_text
from itemize.report import build

HERE = Path(__file__).resolve().parent
MAX_FILE = 4_000_000  # bytes, before base64; a Lambda function URL accepts 6 MB requests
MAX_TEXT = 200_000


class RateLimit:
    def __init__(self, per_minute: int) -> None:
        self.per_minute, self.hits = per_minute, defaultdict(deque)  # type: ignore[var-annotated]

    def check(self, key: str) -> None:
        q, t = self.hits[key], time.monotonic()
        while q and t - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise HTTPException(429, "Too many checks. Wait a minute and try again.")
        q.append(t)


class Stay(BaseModel):
    admitted: date | None = None
    discharged: date | None = None


class Household(BaseModel):
    size: int | None = Field(default=None, ge=1, le=20)
    income: float | None = Field(default=None, ge=0, le=10_000_000)
    state: str = Field(default="", max_length=2)


class Who(BaseModel):
    provider: str = Field(default="", max_length=120)
    account: str = Field(default="", max_length=60)
    name: str = Field(default="", max_length=80)


class CheckRequest(BaseModel):
    text: str | None = Field(default=None, max_length=MAX_TEXT)
    file: str | None = Field(default=None, description="base64 of a PDF, JPEG or PNG")
    stay: Stay = Stay()
    eob_you_owe: float | None = Field(default=None, ge=0, le=10_000_000)
    answers: dict[str, str | float | None] = Field(default_factory=dict)
    household: Household = Household()
    who: Who = Who()


def create_app(static_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="Itemize", version="1.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    limit = RateLimit(int(os.environ.get("ITEMIZE_RATE", "12")))
    static = static_dir or HERE / "web"

    @app.middleware("http")
    async def headers(request: Request, call_next: Any) -> Response:
        if request.method == "POST" and request.headers.get("x-itemize") != "1":
            return JSONResponse({"detail": "Missing X-Itemize header."}, status_code=403)
        resp: Response = await call_next(request)
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; connect-src 'self'; "
            "font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def client(request: Request) -> str:
        return request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?")

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "photos": ocr.available()}

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {"questions": rights.QUESTIONS, "photos": ocr.available()}

    @app.post("/api/check")
    def run_check(body: CheckRequest, request: Request) -> dict[str, Any]:
        limit.check(client(request))
        try:
            if body.file:
                try:
                    data = base64.b64decode(body.file, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise HTTPException(400, "The file could not be read. Try uploading it again.") from exc
                if len(data) > MAX_FILE:
                    raise HTTPException(413, "That file is too large. Use a PDF under 4 MB, or a photo.")
                reading = read_bytes(data)
            elif body.text and body.text.strip():
                reading = read_text(body.text)
            else:
                raise HTTPException(400, "Add a bill: upload a PDF or photo, or paste its text.")
        except ReadError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not reading.rows:
            raise HTTPException(422, "No text was found. If this is a photo, retake it flat, in good light, with the whole page in view.")
        ctx = checks.Context(
            admitted=body.stay.admitted,
            discharged=body.stay.discharged,
            eob_you_owe=round(body.eob_you_owe * 100) if body.eob_you_owe is not None else None,
        )
        answers = {k: v for k, v in body.answers.items() if k in rights.QUESTIONS or k in ("gfe_total", "bill_total", "bill_date")}
        return build(reading, ctx, answers, body.household.model_dump(), body.who.model_dump())

    if static.exists():
        app.mount("/", StaticFiles(directory=static, html=True), name="web")
    return app
