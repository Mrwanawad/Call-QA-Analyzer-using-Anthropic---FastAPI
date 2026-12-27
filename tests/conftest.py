"""Shared fixtures. No test needs an API key or network: LLMs are stubbed at the provider interface."""

from __future__ import annotations

import os

# Force the same environment locally and in CI: fake provider, dummy keys, no database.
os.environ["LLM_PROVIDER"] = "fake"
os.environ["ANTHROPIC_API_KEY"] = "test-key-not-real"
os.environ["OPENAI_API_KEY"] = "test-key-not-real"
os.environ["DATABASE_URL"] = ""
os.environ["LLM_PROVIDER_CHAIN"] = ""
os.environ["NVIDIA_API_KEY"] = ""

import asyncio  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import analyzer  # noqa: E402
from app.config import settings  # noqa: E402
from app.llm.base import LLMCall, LLMProvider  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AgentPerformance,
    ComplianceFlag,
    LLMAnalysis,
)

TRANSCRIPT = (
    "Agent: Records department, what do you need?\n"
    "Caller: I need my records sent to my new doctor.\n"
    "Agent: Nah, we have your name, that's enough. I'll fax it over today."
)


def make_analysis(**overrides) -> LLMAnalysis:
    data = dict(
        overall_assessment="escalate",
        assessment_reasoning="Records released without identity verification.",
        compliance_flags=[
            ComplianceFlag(
                type="hipaa_concern",
                severity="critical",
                description="Agent skipped identity verification.",
                transcript_excerpt="Nah, we have your name, that's enough.",
            )
        ],
        agent_performance=AgentPerformance(
            professionalism_score=0.3,
            accuracy_score=0.4,
            resolution_score=0.6,
            strengths=[],
            improvements=["Verify identity before releasing records."],
        ),
        escalation_required=True,
        escalation_reason="HIPAA: records released without verification.",
    )
    data.update(overrides)
    return LLMAnalysis(**data)


class StubProvider(LLMProvider):
    """Plays back a script: each item is an LLMAnalysis to return or an exception to raise."""

    name = "stub"
    model = "claude-opus-5-5"

    def __init__(self, script=None, delay: float = 0.0):
        self.script = list(script or [])
        self.delay = delay
        self.calls = 0
        self.in_flight = 0
        self.max_in_flight = 0

    async def _complete(self, system_prompt: str, user_prompt: str) -> LLMCall:
        self.calls += 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            item = self.script.pop(0) if self.script else make_analysis()
            if isinstance(item, BaseException):
                raise item
            if callable(item):
                item = item(user_prompt)
            return LLMCall(analysis=item, provider=self.name, model=self.model, input_tokens=1000, output_tokens=500)
        finally:
            self.in_flight -= 1


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    monkeypatch.setattr(settings, "llm_retry_base_seconds", 0.0)
    monkeypatch.setattr(analyzer, "_semaphore", None)


@pytest.fixture
def use_provider(monkeypatch):
    def _install(provider: LLMProvider) -> LLMProvider:
        monkeypatch.setattr(analyzer, "get_provider", lambda: provider)
        return provider

    return _install


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def call_payload(call_id: str = "CALL-T1", transcript: str = TRANSCRIPT) -> dict:
    return {
        "call_id": call_id,
        "agent_name": "Kevin Brooks",
        "call_date": "2025-01-16",
        "call_duration_seconds": 120,
        "department": "Records",
        "transcript": transcript,
    }
