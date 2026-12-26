"""OpenAI provider: Responses API with structured outputs (responses.parse)."""

from __future__ import annotations

import openai

from app.config import settings
from app.llm.base import LLMCall, LLMOutputError, LLMProvider
from app.models import LLMAnalysis


class OpenAIProvider(LLMProvider):
    name = "openai"
    transient_errors = (
        openai.RateLimitError,
        openai.APITimeoutError,
        openai.APIConnectionError,
        openai.InternalServerError,
    )

    def __init__(self) -> None:
        self.model = settings.openai_model
        self.client = openai.AsyncOpenAI(
            api_key=settings.openai_api_key or None,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,  # retries are handled in LLMProvider.analyze
        )

    async def _complete(self, system_prompt: str, user_prompt: str) -> LLMCall:
        response = await self.client.responses.parse(
            model=self.model,
            instructions=system_prompt,
            input=user_prompt,
            max_output_tokens=settings.max_output_tokens,
            reasoning={"effort": settings.openai_reasoning_effort},
            text_format=LLMAnalysis,
            store=False,
        )
        if response.status == "incomplete":
            reason = response.incomplete_details.reason if response.incomplete_details else "unknown"
            raise LLMOutputError(f"model output incomplete ({reason})")
        analysis = response.output_parsed
        if analysis is None:
            raise LLMOutputError("no parsed output in response (refusal or empty)")
        usage = response.usage
        return LLMCall(
            analysis=analysis,
            provider=self.name,
            model=response.model,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
        )
