"""Persistence, exercised against SQLite with the same async SQLAlchemy code used for Postgres."""

import pytest

from app import db
from tests.conftest import StubProvider, call_payload


@pytest.fixture
async def database(tmp_path):
    await db.init_db(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    yield
    await db.close_db()


def test_postgres_urls_get_the_async_driver():
    assert db._async_url("postgres://u:p@h/d") == "postgresql+asyncpg://u:p@h/d"
    assert db._async_url("postgresql://u:p@h/d") == "postgresql+asyncpg://u:p@h/d"


async def test_successful_analysis_is_stored_without_the_transcript(database, use_provider):
    from app.analyzer import analyze_call
    from app.models import CallTranscriptRequest

    use_provider(StubProvider())
    request = CallTranscriptRequest(**call_payload("STORE-1"))
    result = await analyze_call(request)
    analysis_id = await db.save(request, result)
    row = await db.get(analysis_id)
    assert row.status == "ok"
    assert row.overall_assessment == "escalate"
    assert row.cost_usd == result.usage.cost_usd
    assert request.transcript not in str(row.result)
    assert len(row.transcript_sha256) == 64


async def test_failures_are_stored_with_their_error_code(database):
    from app.models import CallTranscriptRequest

    analysis_id = await db.save(CallTranscriptRequest(**call_payload("FAIL-1")), error_code="llm_unavailable")
    row = await db.get(analysis_id)
    assert (row.status, row.error_code, row.result) == ("error", "llm_unavailable", None)


async def test_save_is_a_no_op_without_a_database():
    from app.models import CallTranscriptRequest

    await db.close_db()
    assert await db.save(CallTranscriptRequest(**call_payload())) is None


def test_stored_results_need_the_admin_token(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "admin_token", "")
    assert client.get("/analyses").status_code == 404
    monkeypatch.setattr(settings, "admin_token", "s3cret")
    assert client.get("/analyses").status_code == 401
    assert client.get("/analyses", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/analyses", headers={"Authorization": "Bearer s3cret"}).status_code == 200
