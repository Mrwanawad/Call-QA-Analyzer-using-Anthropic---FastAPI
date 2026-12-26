"""Offline provider: no network, no key, deterministic.

It does NOT judge calls. It exists so the API, Docker image and UI can be smoke-tested
without an API key (LLM_PROVIDER=fake). Every result says so in its reasoning.
"""

from __future__ import annotations

import re

from app.llm.base import LLMCall, LLMProvider
from app.models import (
    AgentPerformance,
    ComplianceFlag,
    ComplianceFlagSeverity,
    ComplianceFlagType,
    LLMAnalysis,
    OverallAssessment,
)

_TRANSCRIPT = re.compile(r"<transcript>\n(.*)\n</transcript>", re.DOTALL)


class FakeProvider(LLMProvider):
    name = "fake"
    model = "fake-qa-model"

    async def _complete(self, system_prompt: str, user_prompt: str) -> LLMCall:
        match = _TRANSCRIPT.search(user_prompt)
        transcript = match.group(1) if match else ""
        first_line = transcript.strip().splitlines()[0] if transcript.strip() else ""
        quote = first_line.split(":", 1)[-1].strip()[:120]
        analysis = LLMAnalysis(
            overall_assessment=OverallAssessment.NEEDS_REVIEW,
            assessment_reasoning="Offline fake provider: no model was called. Set LLM_PROVIDER to anthropic or openai for a real analysis.",
            compliance_flags=[
                ComplianceFlag(
                    type=ComplianceFlagType.PROTOCOL_VIOLATION,
                    severity=ComplianceFlagSeverity.MINOR,
                    description="Placeholder flag from the offline provider.",
                    transcript_excerpt=quote,
                )
            ]
            if quote
            else [],
            agent_performance=AgentPerformance(
                professionalism_score=0.5,
                accuracy_score=0.5,
                resolution_score=0.5,
                strengths=[],
                improvements=["Run with a real provider."],
            ),
            escalation_required=False,
            escalation_reason=None,
        )
        return LLMCall(
            analysis=analysis,
            provider=self.name,
            model=self.model,
            input_tokens=len(user_prompt) // 4,
            output_tokens=200,
        )
