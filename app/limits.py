"""Usage limits for the public demo: per-IP hourly cap plus a global daily budget of LLM calls.

In memory on purpose: the demo runs as one process, and a restart resetting the counters is
acceptable. Both limits are off (0) unless set, so private deployments are unaffected.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from app.config import settings


class LimitExceeded(Exception):
    def __init__(self, message: str, retry_after_seconds: int):
        super().__init__(message)
        self.message = message
        self.retry_after_seconds = retry_after_seconds


class UsageLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._day = ""
        self._day_count = 0

    def reset(self) -> None:
        self._hits.clear()
        self._day, self._day_count = "", 0

    def check(self, client_ip: str, calls: int = 1) -> None:
        """Reserve `calls` analyses for this client, or raise LimitExceeded."""
        now = time.time()
        per_hour = settings.rate_limit_per_ip_per_hour
        if per_hour:
            hits = self._hits[client_ip]
            while hits and hits[0] <= now - 3600:
                hits.popleft()
            if len(hits) + calls > per_hour:
                retry = int(3600 - (now - hits[0])) + 1 if hits else 3600
                raise LimitExceeded(f"Limit of {per_hour} analyses per hour reached for this address.", retry)

        budget = settings.daily_call_budget
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        if today != self._day:
            self._day, self._day_count = today, 0
        if budget and self._day_count + calls > budget:
            seconds_left = 86400 - int(now % 86400)
            raise LimitExceeded("The demo's daily analysis budget is used up. It resets at 00:00 UTC.", seconds_left)

        if per_hour:
            self._hits[client_ip].extend([now] * calls)
        self._day_count += calls

    def remaining_today(self) -> int | None:
        if not settings.daily_call_budget:
            return None
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        used = self._day_count if today == self._day else 0
        return max(0, settings.daily_call_budget - used)


limiter = UsageLimiter()
