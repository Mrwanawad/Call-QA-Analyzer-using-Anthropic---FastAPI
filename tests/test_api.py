"""Endpoint behaviour with a stubbed LLM."""

import anthropic
import httpx2

from app import analyzer
from app.config import settings
from tests.conftest import StubProvider, call_payload, make_analysis


def test_analyze_call_returns_verdict_with_verified_evidence_and_usage(client, use_provider):
    use_provider(StubProvider())
    response = client.post("/analyze-call", json=call_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["call_id"] == "CALL-T1"  # set by the server, not the model
    assert body["overall_assessment"] == "escalate"
    assert body["compliance_flags"][0]["excerpt_verified"] is True
    assert body["compliance_flags"][0]["excerpt_span"] is not None
    assert body["usage"]["cost_usd"] == 0.014  # 1000 in * $4/M + 500 out * $20/M
    assert body["usage"]["attempts"] == 1


def test_fabricated_excerpt_is_marked_unverified(client, use_provider):
    analysis = make_analysis()
    analysis.compliance_flags[0].transcript_excerpt = "I don't care about HIPAA."
    use_provider(StubProvider([analysis]))
    body = client.post("/analyze-call", json=call_payload()).json()
    assert body["compliance_flags"][0]["excerpt_verified"] is False
    assert body["compliance_flags"][0]["excerpt_span"] is None


def test_escalation_signals_are_reconciled_to_the_safer_verdict(client, use_provider):
    use_provider(StubProvider([make_analysis(overall_assessment="needs_review", escalation_required=True)]))
    body = client.post("/analyze-call", json=call_payload()).json()
    assert body["overall_assessment"] == "escalate"
    assert body["escalation_required"] is True


def test_errors_do_not_leak_exception_text(client, use_provider):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    secret_detail = "invalid x-api-key sk-ant-SECRET"
    error = anthropic.AuthenticationError(secret_detail, response=httpx2.Response(401, request=request), body=None)
    use_provider(StubProvider([error]))
    response = client.post("/analyze-call", json=call_payload())
    assert response.status_code == 500
    assert "SECRET" not in response.text and "x-api-key" not in response.text
    error_body = response.json()["error"]
    assert error_body["code"] == "llm_misconfigured"
    assert error_body["request_id"] == response.headers["x-request-id"]


def test_batch_returns_a_result_or_an_error_per_call(client, use_provider):
    from app.llm.base import LLMOutputError

    class FailsForOneAgent(StubProvider):
        async def _complete(self, system_prompt, user_prompt):
            if "Agent: Broken Agent" in user_prompt:
                raise LLMOutputError("bad")
            return await super()._complete(system_prompt, user_prompt)

    use_provider(FailsForOneAgent())
    broken = call_payload("B") | {"agent_name": "Broken Agent"}
    payload = {"transcripts": [call_payload("A"), broken, call_payload("C")]}
    response = client.post("/batch-analyze", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert (body["succeeded"], body["failed"]) == (2, 1)
    statuses = {item["call_id"]: item["status"] for item in body["results"]}
    assert statuses == {"A": "ok", "B": "error", "C": "ok"}
    failed = next(item for item in body["results"] if item["status"] == "error")
    assert failed["error"]["code"] == "model_output_invalid"
    assert failed["result"] is None


def test_batch_respects_the_concurrency_cap(client, use_provider, monkeypatch):
    monkeypatch.setattr(settings, "max_concurrent_llm_calls", 2)
    provider = use_provider(StubProvider(delay=0.05))
    payload = {"transcripts": [call_payload(f"C{i}") for i in range(8)]}
    body = client.post("/batch-analyze", json=payload).json()
    assert body["succeeded"] == 8
    assert provider.max_in_flight == 2


def test_batch_size_is_limited(client):
    payload = {"transcripts": [call_payload(f"C{i}") for i in range(settings.max_batch_size + 1)]}
    assert client.post("/batch-analyze", json=payload).status_code == 422


def test_missing_key_is_a_clear_configuration_error(client, monkeypatch):
    analyzer.get_provider.cache_clear()
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    response = client.post("/analyze-call", json=call_payload())
    analyzer.get_provider.cache_clear()
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "llm_misconfigured"


def test_provider_client_is_built_once():
    analyzer.get_provider.cache_clear()
    assert analyzer.get_provider() is analyzer.get_provider()
    analyzer.get_provider.cache_clear()


def test_fake_provider_runs_end_to_end_without_a_key(client):
    analyzer.get_provider.cache_clear()
    body = client.post("/analyze-call", json=call_payload()).json()
    assert body["usage"]["provider"] == "fake"
    assert body["compliance_flags"][0]["excerpt_verified"] is True
    analyzer.get_provider.cache_clear()
