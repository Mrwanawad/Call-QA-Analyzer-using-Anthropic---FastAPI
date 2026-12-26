"""FastAPI application: call transcript QA analysis."""

from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app import db
from app.analyzer import analyze_call
from app.config import settings
from app.errors import to_public_error
from app.models import (
    BatchAnalyzeRequest,
    BatchAnalyzeResponse,
    BatchItemError,
    BatchItemResult,
    CallAnalysisResponse,
    CallTranscriptRequest,
)

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.init_db()
    yield
    await db.close_db()


app = FastAPI(
    title="Call QA Analyzer",
    description=(
        "Quality analysis for clinic phone call transcripts: compliance flags with verified "
        "evidence, agent scores and an escalation decision."
    ),
    version="2.0.0",
    lifespan=lifespan,
)


class AnalysisFailed(Exception):
    def __init__(self, cause: BaseException):
        self.cause = cause


@app.middleware("http")
async def request_id(request: Request, call_next):
    request.state.request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    response = await call_next(request)
    response.headers["x-request-id"] = request.state.request_id
    return response


@app.exception_handler(AnalysisFailed)
async def analysis_failed_handler(request: Request, exc: AnalysisFailed) -> JSONResponse:
    public = to_public_error(exc.cause)
    return JSONResponse(
        status_code=public.status,
        content={
            "error": {
                "code": public.code,
                "message": public.message,
                "request_id": request.state.request_id,
            }
        },
    )


async def analyze_and_record(item: CallTranscriptRequest, request_id: str) -> CallAnalysisResponse:
    try:
        result = await analyze_call(item)
    except Exception as exc:
        logger.exception("analysis failed | request_id=%s call=%s", request_id, item.call_id)
        await db.save(item, error_code=to_public_error(exc).code)
        raise
    result.analysis_id = await db.save(item, result)
    return result


@app.post("/analyze-call", response_model=CallAnalysisResponse)
async def post_analyze_call(body: CallTranscriptRequest, request: Request) -> CallAnalysisResponse:
    """Analyze one call transcript."""
    try:
        return await analyze_and_record(body, request.state.request_id)
    except Exception as exc:
        raise AnalysisFailed(exc) from exc


@app.post("/batch-analyze", response_model=BatchAnalyzeResponse)
async def post_batch_analyze(body: BatchAnalyzeRequest, request: Request) -> BatchAnalyzeResponse:
    """Analyze up to MAX_BATCH_SIZE calls. Each call succeeds or fails on its own."""

    async def one(item: CallTranscriptRequest) -> BatchItemResult:
        try:
            result = await analyze_and_record(item, request.state.request_id)
            return BatchItemResult(call_id=item.call_id, status="ok", result=result)
        except Exception as exc:
            public = to_public_error(exc)
            return BatchItemResult(
                call_id=item.call_id,
                status="error",
                error=BatchItemError(code=public.code, message=public.message),
            )

    # Concurrency is capped inside analyze_call (MAX_CONCURRENT_LLM_CALLS), not here.
    results = await asyncio.gather(*(one(item) for item in body.transcripts))
    succeeded = sum(r.status == "ok" for r in results)
    return BatchAnalyzeResponse(succeeded=succeeded, failed=len(results) - succeeded, results=results)


def require_admin(authorization: str = Header(default="")) -> None:
    """Stored results include quoted excerpts, so reading them needs ADMIN_TOKEN."""
    if not settings.admin_token:
        raise HTTPException(status_code=404, detail="Not Found")
    if not secrets.compare_digest(authorization, f"Bearer {settings.admin_token}"):
        raise HTTPException(status_code=401, detail="admin token required")


@app.get("/analyses", dependencies=[Depends(require_admin)])
async def list_analyses(limit: int = Query(20, ge=1, le=200)) -> list[dict]:
    """Most recent stored analyses (summary rows). Empty when no database is configured."""
    rows = await db.recent(limit)
    return [
        {
            "analysis_id": r.id,
            "created_at": r.created_at,
            "call_id": r.call_id,
            "department": r.department,
            "status": r.status,
            "error_code": r.error_code,
            "overall_assessment": r.overall_assessment,
            "escalation_required": r.escalation_required,
            "model": r.model,
            "cost_usd": r.cost_usd,
            "latency_ms": r.latency_ms,
        }
        for r in rows
    ]


@app.get("/analyses/{analysis_id}", dependencies=[Depends(require_admin)])
async def get_analysis(analysis_id: int) -> dict:
    row = await db.get(analysis_id)
    if row is None:
        raise HTTPException(status_code=404, detail="analysis not found")
    return {"analysis_id": row.id, "created_at": row.created_at, "status": row.status, "result": row.result}


@app.get("/health")
async def health_check() -> dict:
    return {"status": "ok", "provider": settings.llm_provider, "database": db.enabled()}
