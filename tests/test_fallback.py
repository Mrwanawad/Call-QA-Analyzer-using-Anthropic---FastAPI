"""Provider failover: no network, providers are stubs that raise real SDK exception types."""

from __future__ import annotations

import asyncio

import anthropic
import httpx
import openai
import pytest

from app import analyzer
from app.config import settings
from app.llm.fallback import FallbackProvider
from app.llm.openai_compat_provider import extract_json
from tests.conftest import StubProvider, call_payload, make_analysis

_REQ = httpx.Request("POST", "https://api.example.test/v1")


def server_error() -> anthropic.InternalServerError:
    return anthropic.InternalServerError("overloaded", response=httpx.Response(529, request=_REQ), body=None)


def bad_request() -> anthropic.BadRequestError:
    return anthropic.BadRequestError("bad payload", response=httpx.Response(400, request=_REQ), body=None)


def auth_error() -> openai.AuthenticationError:
    return openai.AuthenticationError("bad key", response=httpx.Response(401, request=_REQ), body=None)


def stub(name: str, script=None, delay: float = 0.0) -> StubProvider:
    provider = StubProvider(script, delay=delay)
    provider.name = name
    provider.transient_errors = (anthropic.InternalServerError,)
    return provider


def run(chain: FallbackProvider):
    return asyncio.run(chain.analyze("system", "user"))


def test_primary_server_error_is_served_by_the_backup():
    primary = stub("anthropic", [server_error()] * 3)
    backup = stub("nvidia")
    call = run(FallbackProvider([primary, backup]))
    assert call.provider == "nvidia"
    assert call.fallback_used is True
    assert call.providers_tried == ["anthropic", "nvidia"]
    assert primary.calls == settings.llm_max_attempts  # primary got its own retries first


def test_healthy_primary_never_touches_the_backup():
    backup = stub("nvidia")
    call = run(FallbackProvider([stub("anthropic"), backup]))
    assert call.provider == "anthropic" and call.fallback_used is False
    assert backup.calls == 0


def test_bad_request_is_not_failed_over():
    backup = stub("nvidia")
    with pytest.raises(anthropic.BadRequestError):
        run(FallbackProvider([stub("anthropic", [bad_request()]), backup]))
    assert backup.calls == 0


def test_bad_key_on_primary_fails_over():
    call = run(FallbackProvider([stub("openai", [auth_error()]), stub("nvidia")]))
    assert call.provider == "nvidia"


def test_when_every_provider_fails_the_last_error_reaches_the_client(client, use_provider):
    use_provider(FallbackProvider([stub("anthropic", [server_error()] * 3), stub("nvidia", [server_error()] * 3)]))
    response = client.post("/analyze-call", json=call_payload())
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_unavailable"


def test_circuit_opens_after_repeated_failures_then_half_opens(monkeypatch):
    monkeypatch.setattr(settings, "circuit_failure_threshold", 2)
    monkeypatch.setattr(settings, "circuit_cooldown_seconds", 60)
    monkeypatch.setattr(settings, "llm_max_attempts", 1)
    primary = stub("anthropic", [server_error(), server_error()])
    chain = FallbackProvider([primary, stub("nvidia")])
    run(chain)
    run(chain)
    assert chain.circuits["anthropic"].state == "open"

    run(chain)  # skipped while open
    assert primary.calls == 2

    chain.circuits["anthropic"].opened_at -= 61  # cooldown over: one trial call, which succeeds
    assert chain.circuits["anthropic"].state == "half_open"
    call = run(chain)
    assert call.provider == "anthropic" and primary.calls == 3
    assert chain.circuits["anthropic"].state == "closed"


def test_slow_primary_cannot_use_up_the_backups_time(monkeypatch):
    monkeypatch.setattr(settings, "call_deadline_seconds", 0.4)
    primary = stub("anthropic", delay=5.0)  # hangs far past the deadline
    call = run(FallbackProvider([primary, stub("nvidia")]))
    assert call.provider == "nvidia"
    assert call.latency_ms < 400


def test_primary_without_a_key_is_reported_as_a_fallback(client, monkeypatch):
    analyzer.get_provider.cache_clear()
    monkeypatch.setattr(settings, "llm_provider_chain", "nvidia,fake")
    monkeypatch.setattr(settings, "nvidia_api_key", "")
    try:
        usage = client.post("/analyze-call", json=call_payload()).json()["usage"]
        assert usage["provider"] == "fake"
        assert usage["fallback_used"] is True
        assert usage["providers_skipped"] == ["nvidia"]
        chain = client.get("/health").json()["providers"]["chain"]
        assert [(c["provider"], c["circuit"]) for c in chain] == [("nvidia", "unavailable"), ("fake", "closed")]
    finally:
        analyzer.get_provider.cache_clear()


def test_backup_without_a_key_is_not_a_fallback(monkeypatch):
    analyzer.get_provider.cache_clear()
    monkeypatch.setattr(settings, "llm_provider_chain", "fake,nvidia")
    monkeypatch.setattr(settings, "nvidia_api_key", "")
    try:
        assert analyzer.get_provider().name == "fake"
    finally:
        analyzer.get_provider.cache_clear()


def test_chain_is_built_from_settings_and_reported_by_health(client, monkeypatch):
    analyzer.get_provider.cache_clear()
    monkeypatch.setattr(settings, "llm_provider_chain", "nvidia, anthropic")
    monkeypatch.setattr(settings, "nvidia_api_key", "test-key-not-real")
    monkeypatch.setattr(settings, "nvidia_model", "some/model")
    try:
        provider = analyzer.get_provider()
        assert isinstance(provider, FallbackProvider)
        assert [p.name for p in provider.providers] == ["nvidia", "anthropic"]
        body = client.get("/health").json()
        assert body["provider"] == "nvidia"
        assert [p["provider"] for p in body["providers"]["chain"]] == ["nvidia", "anthropic"]
    finally:
        analyzer.get_provider.cache_clear()


def test_response_reports_which_provider_served_the_call(client, use_provider):
    use_provider(FallbackProvider([stub("anthropic", [server_error()] * 3), stub("nvidia", [make_analysis()])]))
    usage = client.post("/analyze-call", json=call_payload()).json()["usage"]
    assert usage["provider"] == "nvidia"
    assert usage["fallback_used"] is True
    assert usage["providers_tried"] == ["anthropic", "nvidia"]
    assert usage["cost_usd"] == 0.0  # NVIDIA API catalog is free


def test_json_is_extracted_from_reasoning_and_code_fences():
    text = '<think>the agent skipped checks {not json}</think>\n```json\n{"a": 1}\n```'
    assert extract_json(text) == '{"a": 1}'
