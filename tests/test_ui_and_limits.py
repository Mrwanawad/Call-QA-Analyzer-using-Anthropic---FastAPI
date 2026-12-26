"""Demo UI routes and usage limits."""

import pytest

from app.config import settings
from app.limits import limiter
from tests.conftest import StubProvider, call_payload


@pytest.fixture(autouse=True)
def fresh_limiter():
    limiter.reset()
    yield
    limiter.reset()


def test_ui_and_samples_are_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "Call QA Analyzer" in page.text
    samples = client.get("/samples").json()
    assert len(samples) >= 8
    assert all(s["call"]["transcript"] for s in samples)


def test_per_ip_hourly_limit_returns_429_with_retry_after(client, use_provider, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_ip_per_hour", 2)
    use_provider(StubProvider())
    assert client.post("/analyze-call", json=call_payload("L1")).status_code == 200
    assert client.post("/analyze-call", json=call_payload("L2")).status_code == 200
    blocked = client.post("/analyze-call", json=call_payload("L3"))
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert int(blocked.headers["retry-after"]) > 0


def test_batch_counts_every_call_against_the_daily_budget(client, use_provider, monkeypatch):
    monkeypatch.setattr(settings, "daily_call_budget", 3)
    use_provider(StubProvider())
    batch = {"transcripts": [call_payload(f"B{i}") for i in range(4)]}
    assert client.post("/batch-analyze", json=batch).status_code == 429
    assert client.post("/analyze-call", json=call_payload()).status_code == 200
    assert client.get("/limits").json()["remaining_today"] == 2


def test_limits_are_off_by_default(client, use_provider):
    use_provider(StubProvider())
    for i in range(5):
        assert client.post("/analyze-call", json=call_payload(f"N{i}")).status_code == 200
