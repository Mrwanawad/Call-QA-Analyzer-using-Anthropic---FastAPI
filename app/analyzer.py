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


def build_provider(name: str) -> LLMProvider:
    """One provider by name. Raises LLMNotConfigured if its key is missing."""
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
    if name == "nvidia":
        if not settings.nvidia_api_key or not settings.nvidia_model:
            raise LLMNotConfigured("NVIDIA_API_KEY and NVIDIA_MODEL must both be set")
        from app.llm.openai_compat_provider import OpenAICompatibleProvider

        return OpenAICompatibleProvider(
            "nvidia",
            settings.nvidia_base_url,
            settings.nvidia_api_key,
            settings.nvidia_model,
            settings.nvidia_json_mode,
        )
    if name == "fake":
        from app.llm.fake_provider import FakeProvider

        return FakeProvider()
    raise LLMNotConfigured(f"Unknown provider '{name}'. Use anthropic, openai, nvidia or fake.")


@lru_cache(maxsize=1)
def get_provider() -> LLMProvider:
    """Build the configured provider (or failover chain) once per process; SDK clients pool connections."""
    names = settings.provider_chain()
    if len(names) == 1:
        return build_provider(names[0])

    providers: list[LLMProvider] = []
    skipped: dict[str, str] = {}
    for name in names:
        try:
            providers.append(build_provider(name))
        except LLMNotConfigured as exc:
            logger.warning("Provider %s in LLM_PROVIDER_CHAIN is unavailable: %s", name, exc)
            if not providers:  # only providers ahead of the first live one make this a fallback
                skipped[name] = str(exc)
    if not providers:
        raise LLMNotConfigured(f"No provider in LLM_PROVIDER_CHAIN={settings.llm_provider_chain} has a key")
    if len(providers) == 1 and not skipped:
        return providers[0]
    from app.llm.fallback import FallbackProvider

    return FallbackProvider(providers, skipped=skipped)


def provider_status() -> dict:
    """What /health reports, so whoever changed the settings can see the switch took effect."""
    try:
        provider = get_provider()
    except LLMNotConfigured as exc:
        return {"configured": False, "chain": settings.provider_chain(), "detail": str(exc)}
    from app.llm.fallback import FallbackProvider

    if isinstance(provider, FallbackProvider):
        return {"configured": True, "chain": provider.status()}
    return {"configured": True, "chain": [{"provider": provider.name, "model": provider.model, "circuit": "closed"}]}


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
            cost_usd=estimate_cost_usd(call.model, call.input_tokens, call.output_tokens, provider=call.provider),
            latency_ms=round(call.latency_ms, 1),
            attempts=call.attempts,
            providers_tried=call.providers_tried or [call.provider],
            fallback_used=call.fallback_used,
            providers_skipped=call.providers_skipped,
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
        "in=%d out=%d cost=$%s latency=%.0fms attempts=%d provider=%s model=%s fallback=%s",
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
        call.provider,
        call.model,
        call.fallback_used,
    )
    return result
