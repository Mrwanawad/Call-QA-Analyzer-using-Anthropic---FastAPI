"""Optional Postgres persistence for analysis results (SQLAlchemy async).

Stores the verdict, the full JSON result, cost and latency for every call, success or failure.
The full transcript is not stored (only its SHA-256), but the result JSON contains the quoted
excerpts and the model's reasoning, so it is still sensitive: the read endpoints need ADMIN_TOKEN.
Tables are created on startup; there is one table, so no migration tool is needed yet.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import settings
from app.models import CallAnalysisResponse, CallTranscriptRequest

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class CallAnalysis(Base):
    __tablename__ = "call_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    call_id: Mapped[str] = mapped_column(String(100), index=True)
    department: Mapped[str] = mapped_column(String(100))
    agent_name: Mapped[str] = mapped_column(String(200))
    transcript_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10))  # ok | error
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    overall_assessment: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    escalation_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


_engine: AsyncEngine | None = None
_sessions: async_sessionmaker | None = None


def _async_url(url: str) -> str:
    # Hosting platforms hand out postgres:// or postgresql:// URLs; SQLAlchemy async needs the driver.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix) :]
    return url


async def init_db(url: str | None = None) -> None:
    global _engine, _sessions
    url = url if url is not None else settings.database_url
    if not url:
        logger.info("DATABASE_URL not set: results will not be persisted")
        return
    _engine = create_async_engine(_async_url(url), pool_pre_ping=True)
    _sessions = async_sessionmaker(_engine, expire_on_commit=False)
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database ready")


async def close_db() -> None:
    global _engine, _sessions
    if _engine is not None:
        await _engine.dispose()
    _engine, _sessions = None, None


def enabled() -> bool:
    return _sessions is not None


async def save(
    request: CallTranscriptRequest,
    result: CallAnalysisResponse | None = None,
    error_code: str | None = None,
) -> int | None:
    """Persist one outcome. Never raises: a database problem must not fail the analysis."""
    if _sessions is None:
        return None
    row = CallAnalysis(
        call_id=request.call_id,
        department=request.department,
        agent_name=request.agent_name,
        transcript_sha256=hashlib.sha256(request.transcript.encode("utf-8")).hexdigest(),
        status="ok" if result else "error",
        error_code=error_code,
    )
    if result:
        row.overall_assessment = result.overall_assessment.value
        row.escalation_required = result.escalation_required
        row.provider = result.usage.provider
        row.model = result.usage.model
        row.input_tokens = result.usage.input_tokens
        row.output_tokens = result.usage.output_tokens
        row.cost_usd = result.usage.cost_usd
        row.latency_ms = result.usage.latency_ms
        row.result = result.model_dump(mode="json", exclude={"analysis_id"})
    try:
        async with _sessions() as session:
            session.add(row)
            await session.commit()
            return row.id
    except Exception:
        logger.exception("could not persist analysis for call %s", request.call_id)
        return None


async def get(analysis_id: int) -> CallAnalysis | None:
    if _sessions is None:
        return None
    async with _sessions() as session:
        return await session.get(CallAnalysis, analysis_id)


async def recent(limit: int = 20) -> list[CallAnalysis]:
    if _sessions is None:
        return []
    async with _sessions() as session:
        rows = await session.scalars(select(CallAnalysis).order_by(CallAnalysis.id.desc()).limit(limit))
        return list(rows)
