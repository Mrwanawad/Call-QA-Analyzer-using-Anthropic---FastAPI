"""Retries: transient errors and malformed output are retried; bad keys and bad requests are not."""

import anthropic
import httpx2
import pytest

from app.llm.base import LLMOutputError
from tests.conftest import StubProvider, make_analysis


def _api_error(cls, status: int):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(status, request=request)
    return cls("error from provider", response=response, body=None)


async def test_bad_api_key_fails_fast_without_retry():
    provider = StubProvider([_api_error(anthropic.AuthenticationError, 401)])
    provider.transient_errors = (anthropic.RateLimitError, anthropic.InternalServerError)
    with pytest.raises(anthropic.AuthenticationError):
        await provider.analyze("system", "user")
    assert provider.calls == 1


async def test_malformed_model_reply_is_retried_then_succeeds():
    provider = StubProvider([LLMOutputError("schema mismatch"), make_analysis()])
    result = await provider.analyze("system", "user")
    assert provider.calls == 2
    assert result.attempts == 2


async def test_rate_limit_is_retried_up_to_max_attempts():
    provider = StubProvider([_api_error(anthropic.RateLimitError, 429)] * 5)
    provider.transient_errors = (anthropic.RateLimitError,)
    with pytest.raises(anthropic.RateLimitError):
        await provider.analyze("system", "user")
    assert provider.calls == 3  # settings.llm_max_attempts
