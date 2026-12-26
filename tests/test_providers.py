"""Provider adapters: request shape and stop-reason handling, with the SDK call mocked."""

from types import SimpleNamespace

import pytest

from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import LLMOutputError
from app.llm.openai_provider import OpenAIProvider
from app.models import LLMAnalysis
from tests.conftest import make_analysis


class Recorder:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    async def __call__(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def anthropic_response(stop_reason="end_turn", parsed=True):
    return SimpleNamespace(
        stop_reason=stop_reason,
        parsed_output=make_analysis() if parsed else None,
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=1200, output_tokens=800),
    )


async def test_anthropic_uses_structured_outputs_and_no_sampling_params():
    provider = AnthropicProvider()
    recorder = Recorder(anthropic_response())
    provider.client = SimpleNamespace(messages=SimpleNamespace(parse=recorder))
    result = await provider._complete("system", "user")
    assert recorder.kwargs["output_format"] is LLMAnalysis
    assert "temperature" not in recorder.kwargs
    assert recorder.kwargs["model"] == "claude-opus-5-5"
    assert result.input_tokens == 1200 and result.output_tokens == 800


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal"])
async def test_anthropic_unusable_stop_reasons_raise_retryable_error(stop_reason):
    provider = AnthropicProvider()
    provider.client = SimpleNamespace(messages=SimpleNamespace(parse=Recorder(anthropic_response(stop_reason))))
    with pytest.raises(LLMOutputError):
        await provider._complete("system", "user")
    assert provider.is_retryable(LLMOutputError("x"))


async def test_openai_uses_responses_parse_and_handles_incomplete():
    provider = OpenAIProvider()
    ok = SimpleNamespace(
        status="completed",
        incomplete_details=None,
        output_parsed=make_analysis(),
        model="gpt-6.2-sol",
        usage=SimpleNamespace(input_tokens=900, output_tokens=700),
    )
    recorder = Recorder(ok)
    provider.client = SimpleNamespace(responses=SimpleNamespace(parse=recorder))
    result = await provider._complete("system", "user")
    assert recorder.kwargs["text_format"] is LLMAnalysis
    assert result.model == "gpt-6.2-sol"

    incomplete = SimpleNamespace(
        status="incomplete", incomplete_details=SimpleNamespace(reason="max_output_tokens"), output_parsed=None
    )
    provider.client = SimpleNamespace(responses=SimpleNamespace(parse=Recorder(incomplete)))
    with pytest.raises(LLMOutputError):
        await provider._complete("system", "user")
