"""Map internal exceptions to safe client-facing errors. Details go to logs only."""

from __future__ import annotations

from dataclasses import dataclass

import anthropic
import openai
from pydantic import ValidationError

from app.llm.base import LLMNotConfigured, LLMOutputError


@dataclass(frozen=True)
class PublicError:
    status: int
    code: str
    message: str


_TRANSIENT = (
    anthropic.RateLimitError,
    anthropic.APITimeoutError,
    anthropic.APIConnectionError,
    anthropic.InternalServerError,
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.InternalServerError,
)
_MISCONFIGURED = (
    LLMNotConfigured,
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
    openai.AuthenticationError,
    openai.PermissionDeniedError,
    openai.NotFoundError,
)


def to_public_error(exc: BaseException) -> PublicError:
    if isinstance(exc, (LLMOutputError, ValidationError)):
        return PublicError(502, "model_output_invalid", "The model did not return a usable analysis. Try again.")
    if isinstance(exc, TimeoutError):
        return PublicError(504, "analysis_timeout", "The analysis took too long. Try again.")
    if isinstance(exc, _TRANSIENT):
        return PublicError(503, "llm_unavailable", "The language model is busy or unreachable. Try again shortly.")
    if isinstance(exc, _MISCONFIGURED):
        return PublicError(500, "llm_misconfigured", "The analysis service is not configured correctly.")
    return PublicError(500, "internal_error", "Unexpected error while analysing the call.")
