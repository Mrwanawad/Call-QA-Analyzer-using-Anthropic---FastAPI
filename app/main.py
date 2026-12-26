"""FastAPI application: call transcript QA analysis."""

from __future__ import annotations

import asyncio
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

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

app = FastAPI(
    title="Call QA Analyzer",
    description=(
        "Quality analysis for clinic phone call transcripts: compliance flags with verified "
        "evidence, agent scores and an escalation decision."
    ),
    version="2.0.0",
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


@app.post("/analyze-call", response_model=CallAnalysisResponse)
async def post_analyze_call(body: CallTranscriptRequest, request: Request) -> CallAnalysisResponse:
    """Analyze one call transcript."""
    try:
        return await analyze_call(body)
    except Exception as exc:
        logger.exception("analysis failed | request_id=%s call=%s", request.state.request_id, body.call_id)
        raise AnalysisFailed(exc) from exc


@app.post("/batch-analyze", response_model=BatchAnalyzeResponse)
async def post_batch_analyze(body: BatchAnalyzeRequest, request: Request) -> BatchAnalyzeResponse:
    """Analyze up to MAX_BATCH_SIZE calls. Each call succeeds or fails on its own."""

    async def one(item: CallTranscriptRequest) -> BatchItemResult:
        try:
            result = await analyze_call(item)
            return BatchItemResult(call_id=item.call_id, status="ok", result=result)
        except Exception as exc:
            logger.exception("batch item failed | request_id=%s call=%s", request.state.request_id, item.call_id)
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


@app.get("/health")
async def health_check() -> dict:
    return {"status": "ok", "provider": settings.llm_provider}
