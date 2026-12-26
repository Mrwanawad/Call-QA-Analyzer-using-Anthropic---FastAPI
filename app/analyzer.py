"""Core analysis: one shared provider, a process-wide concurrency cap, evidence checks."""

from __future__ import annotations

import asyncio
import logging
from functools import lru_cache

from app.config import settings
from app.evidence import excerpt_in_transcript, find_span
from app.llm.base import LLMCall, LLMNotConfigured, LLMProvider
from app.models import (
    CallAnalysisResponse,
    CallTranscriptRequest,
    CallUsage,
    OverallAssessment,
    VerifiedComplianceFlag,
)
from app.pricing import estimate_cost_usd
from app.prompts import build_system_prompt, build_user_prompt

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_provider() -> LLMProvider:
    """Build the configured provider once per process; its SDK client pools connections."""
    name = settings.llm_provider.lower()
    if name == "anthropic":
        if not settings.anthropic_api_key:
            raise LLMNotConfigured("ANTHROPIC_API_KEY is not set")
        from app.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider()
    if name == "openai":
        if not settings.openai_api_key:
            raise LLMNotConfigured("OPENAI_API_KEY is not set")
        from app.llm.openai_provider import OpenAIProvider

        return OpenAIProvider()
    if name == "fake":
        from app.llm.fake_provider import FakeProvider

        return FakeProvider()
    raise LLMNotConfigured(f"Unknown LLM_PROVIDER '{settings.llm_provider}'. Use anthropic, openai or fake.")


_semaphore: asyncio.Semaphore | None = None


def _llm_slots() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(settings.max_concurrent_llm_calls)
    return _semaphore


def build_response(request: CallTranscriptRequest, call: LLMCall) -> CallAnalysisResponse:
    analysis = call.analysis
    flags = []
    for flag in analysis.compliance_flags:
        span = find_span(flag.transcript_excerpt, request.transcript)
        flags.append(
            VerifiedComplianceFlag(
                **flag.model_dump(),
                excerpt_verified=excerpt_in_transcript(flag.transcript_excerpt, request.transcript),
                excerpt_span=list(span) if span else None,
            )
        )

    # One rule, applied server-side: escalate if either signal says so (never silently drop one).
    escalate = analysis.escalation_required or analysis.overall_assessment == OverallAssessment.ESCALATE
    return CallAnalysisResponse(
        call_id=request.call_id,
        overall_assessment=OverallAssessment.ESCALATE if escalate else analysis.overall_assessment,
        assessment_reasoning=analysis.assessment_reasoning,
        compliance_flags=flags,
        agent_performance=analysis.agent_performance,
        escalation_required=escalate,
        escalation_reason=analysis.escalation_reason if escalate else None,
        usage=CallUsage(
            provider=call.provider,
            model=call.model,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cost_usd=estimate_cost_usd(call.model, call.input_tokens, call.output_tokens),
            latency_ms=round(call.latency_ms, 1),
            attempts=call.attempts,
        ),
    )


async def analyze_call(request: CallTranscriptRequest) -> CallAnalysisResponse:
    provider = get_provider()
    system_prompt = build_system_prompt(request.department)
    user_prompt = build_user_prompt(
        agent_name=request.agent_name,
        call_date=request.call_date,
        call_duration_seconds=request.call_duration_seconds,
        department=request.department,
        transcript=request.transcript,
    )
    async with asyncio.timeout(settings.call_deadline_seconds):
        async with _llm_slots():
            call = await provider.analyze(system_prompt, user_prompt)

    result = build_response(request, call)
    unverified = sum(not f.excerpt_verified for f in result.compliance_flags)
    logger.info(
        "call=%s assessment=%s escalate=%s flags=%d unverified_excerpts=%d "
        "in=%d out=%d cost=$%s latency=%.0fms attempts=%d model=%s",
        request.call_id,
        result.overall_assessment.value,
        result.escalation_required,
        len(result.compliance_flags),
        unverified,
        call.input_tokens,
        call.output_tokens,
        result.usage.cost_usd,
        call.latency_ms,
        call.attempts,
        call.model,
    )
    return result
