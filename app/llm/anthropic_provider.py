"""Anthropic provider: Messages API with structured outputs (messages.parse)."""

from __future__ import annotations

import anthropic

from app.config import settings
from app.llm.base import LLMCall, LLMOutputError, LLMProvider
from app.models import LLMAnalysis


class AnthropicProvider(LLMProvider):
    name = "anthropic"
    transient_errors = (
        anthropic.RateLimitError,
        anthropic.APITimeoutError,
        anthropic.APIConnectionError,
        anthropic.InternalServerError,
    )

    def __init__(self) -> None:
        self.model = settings.anthropic_model
        self.client = anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key or None,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,  # retries are handled in LLMProvider.analyze
        )

    async def _complete(self, system_prompt: str, user_prompt: str) -> LLMCall:
        response = await self.client.messages.parse(
            model=self.model,
            max_tokens=settings.max_output_tokens,
            output_config={"effort": settings.anthropic_effort},
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
            output_format=LLMAnalysis,
        )
        if response.stop_reason == "refusal":
            raise LLMOutputError("model refused the request")
        if response.stop_reason == "max_tokens":
            raise LLMOutputError("model output was truncated (max_tokens)")
        analysis = response.parsed_output
        if analysis is None:
            raise LLMOutputError("no parsed output in response")
        return LLMCall(
            analysis=analysis,
            provider=self.name,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
