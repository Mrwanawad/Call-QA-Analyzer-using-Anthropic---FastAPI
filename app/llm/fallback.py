"""Provider failover: an ordered chain of providers, each behind a circuit breaker.

LLM_PROVIDER_CHAIN=anthropic,nvidia means: try Anthropic; if it is down, rate limited, timing
out, misconfigured or returning unusable output, serve the call from NVIDIA instead.

- Fails over on: 429, 5xx, timeouts, connection errors, auth/permission/unknown-model errors,
  and output that stayed unusable after the provider's own retries.
- Does not fail over on a 400 Bad Request: that is our payload, and every provider would refuse it.
- Time budget: each provider gets an equal share of what is left of CALL_DEADLINE_SECONDS, so a
  slow primary can never use up the time the fallback needs. A primary that fails fast hands its
  unused time on.
- Circuit breaker: after CIRCUIT_FAILURE_THRESHOLD failures in a row a provider is skipped for
  CIRCUIT_COOLDOWN_SECONDS, then gets one trial call (half-open). State is per process, so on
  serverless it is best effort, like the usage limits. If every circuit is open, all providers
  are tried anyway: a slow answer beats none.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

import anthropic
import openai

from app.config import settings
from app.llm.base import LLMCall, LLMProvider

logger = logging.getLogger(__name__)

_NO_FAILOVER = (anthropic.BadRequestError, openai.BadRequestError)
_CONFIG_ERRORS = (
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
    openai.AuthenticationError,
    openai.PermissionDeniedError,
    openai.NotFoundError,
)


def should_fail_over(exc: BaseException) -> bool:
    return not isinstance(exc, _NO_FAILOVER)


@dataclass
class Circuit:
    failures: int = 0
    opened_at: float | None = None

    def is_open(self, now: float) -> bool:
        return self.opened_at is not None and now - self.opened_at < settings.circuit_cooldown_seconds

    def record_success(self) -> None:
        self.failures, self.opened_at = 0, None

    def record_failure(self, now: float) -> None:
        self.failures += 1
        if self.failures >= settings.circuit_failure_threshold:
            self.opened_at = now

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "open" if self.is_open(time.monotonic()) else "half_open"


class FallbackProvider(LLMProvider):
    name = "chain"

    def __init__(self, providers: list[LLMProvider], skipped: dict[str, str] | None = None) -> None:
        if not providers:
            raise ValueError("a fallback chain needs at least one provider")
        self.providers = providers
        # Providers named in the chain but not usable at all (e.g. no API key), with the reason.
        # Listed before the live ones because the chain order put them first.
        self.skipped = skipped or {}
        self.model = providers[0].model
        self.circuits = {p.name: Circuit() for p in providers}

    async def _complete(self, system_prompt: str, user_prompt: str) -> LLMCall:  # pragma: no cover
        raise NotImplementedError("FallbackProvider overrides analyze()")

    def _order(self, now: float) -> list[LLMProvider]:
        ready = [p for p in self.providers if not self.circuits[p.name].is_open(now)]
        return ready or list(self.providers)

    async def analyze(self, system_prompt: str, user_prompt: str) -> LLMCall:
        start = time.monotonic()
        deadline = start + settings.call_deadline_seconds
        order = self._order(start)
        tried: list[str] = []
        last_exc: BaseException | None = None

        for index, provider in enumerate(order):
            now = time.monotonic()
            share = (deadline - now) / (len(order) - index)
            if share <= 0:
                break
            tried.append(provider.name)
            try:
                async with asyncio.timeout(share):
                    call = await provider.analyze(system_prompt, user_prompt)
            except Exception as exc:
                last_exc = exc
                self.circuits[provider.name].record_failure(time.monotonic())
                level = logging.ERROR if isinstance(exc, _CONFIG_ERRORS) else logging.WARNING
                logger.log(level, "provider=%s failed (%s), failing over", provider.name, type(exc).__name__)
                if not should_fail_over(exc):
                    raise
                continue
            self.circuits[provider.name].record_success()
            call.providers_tried = tried
            call.providers_skipped = list(self.skipped)
            call.fallback_used = len(tried) > 1 or provider is not self.providers[0] or bool(self.skipped)
            call.latency_ms = (time.monotonic() - start) * 1000
            return call

        assert last_exc is not None
        raise last_exc

    def status(self) -> list[dict]:
        skipped = [
            {"provider": n, "model": None, "circuit": "unavailable", "reason": r} for n, r in self.skipped.items()
        ]
        live = [{"provider": p.name, "model": p.model, "circuit": self.circuits[p.name].state} for p in self.providers]
        return skipped + live
