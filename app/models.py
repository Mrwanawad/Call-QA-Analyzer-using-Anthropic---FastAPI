"""Pydantic models: API input, the schema the LLM must fill, and the API output."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from app.config import settings

# ── Input ─────────────────────────────────────────────────────────────────────


class CallTranscriptRequest(BaseModel):
    call_id: str = Field(min_length=1, max_length=100)
    agent_name: str = Field(min_length=1, max_length=200)
    call_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD")
    call_duration_seconds: int = Field(ge=0)
    department: str = Field(
        max_length=100,
        description='e.g. "Scheduling", "Onboarding", "Helpdesk", "Follow-Ups", "Records"',
    )
    transcript: str = Field(min_length=1, max_length=settings.max_transcript_chars)


class BatchAnalyzeRequest(BaseModel):
    transcripts: list[CallTranscriptRequest] = Field(min_length=1, max_length=settings.max_batch_size)


# ── What the model must return (enforced with structured outputs) ─────────────


class OverallAssessment(StrEnum):
    PASS = "pass"
    NEEDS_REVIEW = "needs_review"
    ESCALATE = "escalate"


class ComplianceFlagType(StrEnum):
    HIPAA_CONCERN = "hipaa_concern"
    MISINFORMATION = "misinformation"
    RUDENESS = "rudeness"
    PROTOCOL_VIOLATION = "protocol_violation"
    POSITIVE_INTERACTION = "positive_interaction"


class ComplianceFlagSeverity(StrEnum):
    CRITICAL = "critical"
    MODERATE = "moderate"
    MINOR = "minor"
    POSITIVE = "positive"


class ComplianceFlag(BaseModel):
    type: ComplianceFlagType
    severity: ComplianceFlagSeverity
    description: str = Field(description="1-2 sentence description of the issue or positive behavior")
    transcript_excerpt: str = Field(description="Verbatim quote copied character-for-character from the transcript")


class AgentPerformance(BaseModel):
    professionalism_score: float = Field(ge=0.0, le=1.0)
    accuracy_score: float = Field(ge=0.0, le=1.0)
    resolution_score: float = Field(ge=0.0, le=1.0)
    strengths: list[str] = Field(max_length=3)
    improvements: list[str] = Field(max_length=3)


class LLMAnalysis(BaseModel):
    """Exactly the fields the model fills in. call_id is set by the server, never the model."""

    overall_assessment: OverallAssessment
    assessment_reasoning: str = Field(description="2-4 sentences explaining the overall assessment")
    compliance_flags: list[ComplianceFlag]
    agent_performance: AgentPerformance
    escalation_required: bool
    escalation_reason: str | None = None


# ── API output ────────────────────────────────────────────────────────────────


class VerifiedComplianceFlag(ComplianceFlag):
    excerpt_verified: bool = Field(
        description="True if transcript_excerpt appears in the transcript (whitespace/quote/case-insensitive)"
    )
    excerpt_span: list[int] | None = Field(
        default=None, description="[start, end) character offsets of the excerpt in the transcript"
    )


class CallUsage(BaseModel):
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None = Field(description="Estimated from list prices; null if model unknown")
    latency_ms: float
    attempts: int
    providers_tried: list[str] = Field(default_factory=list, description="Providers called, in order")
    fallback_used: bool = Field(default=False, description="True when a backup provider served the call")
    providers_skipped: list[str] = Field(
        default_factory=list, description="Providers ahead in the chain that were unavailable (e.g. no key)"
    )


class CallAnalysisResponse(BaseModel):
    call_id: str
    analysis_id: int | None = Field(default=None, description="Row id when results are persisted")
    overall_assessment: OverallAssessment
    assessment_reasoning: str
    compliance_flags: list[VerifiedComplianceFlag]
    agent_performance: AgentPerformance
    escalation_required: bool
    escalation_reason: str | None = None
    usage: CallUsage


class BatchItemError(BaseModel):
    code: str
    message: str


class BatchItemResult(BaseModel):
    call_id: str
    status: str = Field(description='"ok" or "error"')
    result: CallAnalysisResponse | None = None
    error: BatchItemError | None = None


class BatchAnalyzeResponse(BaseModel):
    succeeded: int
    failed: int
    results: list[BatchItemResult]
