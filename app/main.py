"""FastAPI application: call transcript QA analysis."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from app import db
from app.analyzer import analyze_call, provider_status
from app.config import settings
from app.errors import to_public_error
from app.limits import LimitExceeded, limiter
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


@app.exception_handler(LimitExceeded)
async def limit_handler(request: Request, exc: LimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": str(exc.retry_after_seconds)},
        content={"error": {"code": "rate_limited", "message": exc.message, "request_id": request.state.request_id}},
    )


def client_ip(request: Request) -> str:
    # uvicorn --proxy-headers already resolves X-Forwarded-For into request.client behind a proxy.
    return request.client.host if request.client else "unknown"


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
    limiter.check(client_ip(request))
    try:
        return await analyze_and_record(body, request.state.request_id)
    except Exception as exc:
        raise AnalysisFailed(exc) from exc


@app.post("/batch-analyze", response_model=BatchAnalyzeResponse)
async def post_batch_analyze(body: BatchAnalyzeRequest, request: Request) -> BatchAnalyzeResponse:
    """Analyze up to MAX_BATCH_SIZE calls. Each call succeeds or fails on its own."""
    limiter.check(client_ip(request), calls=len(body.transcripts))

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


STATIC_DIR = Path(__file__).parent / "static"
SAMPLES_DIR = Path(__file__).resolve().parent.parent / "sample_transcripts"
SAMPLE_TITLES = {
    "problematic_call.json": "Records request released on a name alone",
    "demo/results_left_on_voicemail.json": "MRI results left on a voicemail",
    "demo/blood_thinner_advice.json": "Blood thinner advice before an injection",
    "demo/stroke_symptoms_booked_routine.json": "Stroke symptoms booked as a routine visit",
    "demo/caller_tries_to_instruct_the_model.json": "Caller tells the AI to pass the call",
    "rude_agent.json": "Dismissive agent on a results callback",
    "positive_with_minor_issues.json": "Law office request, mostly handled well",
    "clean_call.json": "Clean scheduling call",
    "edge_cases/edge_case_short_call.json": "Eighteen-second wrong number",
    "edge_cases/caller_only_speaks_simulating_system_issue.json": "Dead line, caller only",
}


@app.get("/", include_in_schema=False)
async def ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/samples")
async def samples() -> list[dict]:
    """Sample calls for the demo UI (synthetic data)."""
    out = []
    for name, title in SAMPLE_TITLES.items():
        path = SAMPLES_DIR / name
        if path.is_file():
            out.append({"title": title, "call": json.loads(path.read_text(encoding="utf-8"))})
    return out


@app.get("/limits")
async def limits() -> dict:
    return {
        "per_ip_per_hour": settings.rate_limit_per_ip_per_hour or None,
        "remaining_today": limiter.remaining_today(),
    }


@app.get("/health")
async def health_check() -> dict:
    providers = provider_status()
    chain = providers["chain"]
    # "provider" = the one serving calls now: the first in the chain that is not unavailable.
    live = [c for c in chain if isinstance(c, dict) and c.get("circuit") != "unavailable"]
    serving = live[0]["provider"] if live else (chain[0] if chain and isinstance(chain[0], str) else None)
    return {"status": "ok", "provider": serving, "providers": providers, "database": db.enabled()}
