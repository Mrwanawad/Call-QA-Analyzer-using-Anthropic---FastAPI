"""Provider interface plus the one place retries happen.

Retry policy:
- transient provider errors (rate limit, timeout, connection, 5xx) -> retried with backoff
- malformed / truncated / refused model output (LLMOutputError) -> retried
- everything else (bad API key, bad request, unknown model) -> fails fast, no retry
SDK-level retries are switched off (max_retries=0) so attempts are counted in one place.
"""

from __future__ import annotations

import abc
import logging
import time
from dataclasses import dataclass, field

from pydantic import ValidationError
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from app.config import settings
from app.models import LLMAnalysis

logger = logging.getLogger(__name__)


class LLMNotConfigured(Exception):
    """The selected provider has no API key (or an unknown provider name)."""


class LLMOutputError(Exception):
    """The model replied, but not with a usable analysis (refusal, truncation, schema mismatch)."""


@dataclass
class LLMCall:
    analysis: LLMAnalysis
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float = 0.0
    attempts: int = 1
    providers_tried: list[str] = field(default_factory=list)
    fallback_used: bool = False
    providers_skipped: list[str] = field(default_factory=list)


class LLMProvider(abc.ABC):
    name: str = ""
    model: str = ""
    # Provider SDK exception classes worth retrying.
    transient_errors: tuple[type[BaseException], ...] = ()

    @abc.abstractmethod
    async def _complete(self, system_prompt: str, user_prompt: str) -> LLMCall:
        """One attempt. Raise LLMOutputError for unusable output."""

    def is_retryable(self, exc: BaseException) -> bool:
        return isinstance(exc, (LLMOutputError, ValidationError, *self.transient_errors))

    async def analyze(self, system_prompt: str, user_prompt: str) -> LLMCall:
        start = time.perf_counter()
        attempts = 0
        async for attempt in AsyncRetrying(
            retry=retry_if_exception(self.is_retryable),
            stop=stop_after_attempt(settings.llm_max_attempts),
            wait=wait_exponential_jitter(
                multiplier=settings.llm_retry_base_seconds, max=10, jitter=settings.llm_retry_base_seconds
            ),
            reraise=True,
            before_sleep=lambda state: logger.warning(
                "LLM attempt %d failed, retrying: %s",
                state.attempt_number,
                type(state.outcome.exception()).__name__,
            ),
        ):
            with attempt:
                attempts += 1
                result = await self._complete(system_prompt, user_prompt)
        result.latency_ms = (time.perf_counter() - start) * 1000
        result.attempts = attempts
        return result
