"""Any OpenAI-compatible Chat Completions endpoint: NVIDIA API catalog, Groq, OpenRouter, vLLM.

These hosts do not implement OpenAI's Responses API, so structured output is requested through
`response_format` (JSON schema or JSON mode) and the reply is always validated against the
LLMAnalysis schema here. A reply that fails validation raises ValidationError, which the base
retry policy (and the fallback chain) already treat as unusable output.
"""

from __future__ import annotations

import json
import re

import openai

from app.config import settings
from app.llm.base import LLMCall, LLMOutputError, LLMProvider
from app.models import LLMAnalysis

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_SCHEMA = json.dumps(LLMAnalysis.model_json_schema())
_JSON_INSTRUCTION = "\n\nReply with one JSON object and nothing else. It must match this JSON schema:\n" + _SCHEMA


def extract_json(text: str) -> str:
    """Strip reasoning blocks and code fences some open models add around the JSON."""
    text = _THINK.sub("", text or "")
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise LLMOutputError("no JSON object in model reply")
    return text[start : end + 1]


class OpenAICompatibleProvider(LLMProvider):
    transient_errors = (
        openai.RateLimitError,
        openai.APITimeoutError,
        openai.APIConnectionError,
        openai.InternalServerError,
    )

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        json_mode: str = "json_schema",
        extra_body: dict | None = None,
    ) -> None:
        self.name = name
        self.model = model
        # json_schema: constrained decoding to the schema. json_object: JSON mode only.
        # none: rely on the prompt (for models that reject response_format).
        self.json_mode = json_mode
        # Host-specific request fields, e.g. NIM's chat_template_kwargs to switch reasoning off.
        self.extra_body = extra_body or {}
        self.client = openai.AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,  # retries are handled in LLMProvider.analyze
        )

    def _response_format(self) -> dict | None:
        if self.json_mode == "json_schema":
            return {
                "type": "json_schema",
                "json_schema": {"name": "call_analysis", "schema": LLMAnalysis.model_json_schema()},
            }
        if self.json_mode == "json_object":
            return {"type": "json_object"}
        return None

    async def _complete(self, system_prompt: str, user_prompt: str) -> LLMCall:
        kwargs: dict = {"extra_body": self.extra_body} if self.extra_body else {}
        if (fmt := self._response_format()) is not None:
            kwargs["response_format"] = fmt
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt + _JSON_INSTRUCTION},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=settings.max_output_tokens,
            temperature=0.0,
            **kwargs,
        )
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise LLMOutputError("model output was truncated (max_tokens)")
        analysis = LLMAnalysis.model_validate_json(extract_json(choice.message.content))
        usage = response.usage
        return LLMCall(
            analysis=analysis,
            provider=self.name,
            model=self.model,  # hosts may echo an internal id (e.g. "private/..."); report the configured one
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
        )
