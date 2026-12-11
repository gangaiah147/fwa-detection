"""HTTP API for the FWA Detection Agent (spec 001 US-01, FR-011; tasks T070, T071; contracts/openapi.yaml).

Synthetic data only. No endpoint denies, holds, approves or adjusts a claim (Constitution Article I).
"""

from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from fwa_agent.pipeline import ROOT, AgentContext, FileRejected, run

CLAIM_ID = r"^C-\d{6}$"


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: str = Field(pattern=CLAIM_ID)
    investigator_id: str = Field(min_length=1, max_length=100)
    decision: Literal["CONFIRMED", "NOT_FRAUD", "NEEDS_MORE_INFO"]
    note: str = Field(default="", max_length=2000)


def _error(status: int, reason: str, detail: str = "") -> JSONResponse:
    body = {"reason": reason}
    if detail:
        body["detail"] = detail
    return JSONResponse(status_code=status, content=body)


def _default_context() -> AgentContext:
    context = AgentContext.from_paths(db_path=os.environ.get("FWA_DB"), audit_path=os.environ.get("FWA_AUDIT_LOG"))
    seed = Path(os.environ.get("FWA_SEED_HISTORY") or ROOT / context.config["population"]["seed_history"])
    if seed.exists():
        context.ensure_seeded(seed)
    return context


def create_app(context: AgentContext | None = None) -> FastAPI:
    state: dict[str, AgentContext] = {}
    run_lock = threading.Lock()

    def ctx() -> AgentContext:
        if "c" not in state:
            state["c"] = context or _default_context()
        return state["c"]

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ctx()  # load config, reference and seed history before the first request
        yield

    app = FastAPI(title="FWA Detection POC API", version="0.2.0", lifespan=lifespan,
                  description="Flags synthetic claims for human review. Never changes payment status.")

    @app.exception_handler(RequestValidationError)
    async def _invalid(_request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = sorted({str(e["loc"][-1]) for e in exc.errors() if e.get("loc")})
        on_decisions = _request.url.path == "/decisions"
        reason = "INVALID_DECISION" if on_decisions and "decision" in fields else "INVALID_REQUEST"
        return _error(422, reason, ", ".join(fields))

    @app.get("/health")
    def health() -> dict:
        c = ctx()
        return {"status": "ok", "config_version": c.config["version"], "stored_lines": c.store.count_lines()}

    @app.post("/upload")
    def upload(file: UploadFile = File(...), as_of_date: date | None = Form(None)):  # noqa: B008
        # Plain def: FastAPI runs it in a worker thread, so /health stays responsive during a long run.
        c = ctx()
        if as_of_date is not None and as_of_date > datetime.now(UTC).date():
            return _error(400, "INVALID_REQUEST", "as_of_date is after today (UTC)")
        limit = c.config["intake"]["max_file_mb"] * 1024 * 1024
        content = file.file.read(limit + 1)  # file name is never used (NFR-007); past the limit is FILE_TOO_LARGE
        try:
            with run_lock:  # one pipeline run at a time: the population must not change mid-run
                out = run(content, c, as_of_date)
        except FileRejected as exc:
            return _error(413 if exc.reason == "FILE_TOO_LARGE" else 400, exc.reason, exc.detail)
        return out.to_dict()

    @app.get("/results/{claim_id}")
    def result(claim_id: str = PathParam(pattern=CLAIM_ID)):
        found = ctx().store.latest_result(claim_id)
        return found if found is not None else _error(404, "CLAIM_NOT_FOUND")

    @app.get("/queue")
    def queue(status: Literal["OPEN", "CLOSED"] = "OPEN", limit: int = Query(50, ge=1, le=500)):
        return ctx().store.queue(status, limit)

    @app.post("/decisions", status_code=201)
    def decisions(body: DecisionIn):
        c = ctx()
        entry = c.store.queue_entry(body.claim_id)
        if entry is None:
            return _error(404, "NOT_IN_QUEUE")
        close = body.decision in ("CONFIRMED", "NOT_FRAUD")
        c.store.record_decision(body.claim_id, entry["run_id"], body.investigator_id, body.decision, body.note, close)
        c.audit.append({"event": "DECISION", "claim_id": body.claim_id, "run_id": entry["run_id"],
                        "investigator_id": body.investigator_id, "decision": body.decision, "note": body.note})
        return {"claim_id": body.claim_id, "decision": body.decision, "queue_status": "CLOSED" if close else "OPEN"}

    return app


app = create_app()
