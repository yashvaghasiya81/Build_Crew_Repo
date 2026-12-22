"""How much room each free model provider has left (spec 021).

`LimitBook` counts calls per bucket (a provider, or one model of it) against the limits in
`configs/model_gateway.yaml`, and rests a bucket after a "limit reached" reply or repeated
failures. The model router asks it which model may take a call now, or how long to wait.
The API is one process, so minute counts live in memory; day counts are also kept in Redis, so a
restart does not forget them. Nothing here ever holds a question, an answer or a key.
"""

import re
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import yaml

from rag.shared.logging import get_logger

_log = get_logger("rag.model_limits")

NEVER = float("inf")
MINUTE = 60.0
# Google resets its daily quota at midnight Pacific. Fixed offset: an hour off in summer only
# means one early or late try, which the provider answers.
_DAY_ZONE = timedelta(hours=-8)


class DayCounter(Protocol):
    """The part of a Redis client used for the day counts."""

    def get(self, name: str) -> Any: ...

    def incr(self, name: str) -> Any: ...

    def expire(self, name: str, time: int) -> Any: ...


@dataclass(frozen=True)
class Limit:
    """What one bucket allows; None = no known limit."""

    per_second: float | None = None
    per_minute: int | None = None
    tokens_per_minute: int | None = None
    per_day: int | None = None


@dataclass(frozen=True)
class GatewayConfig:
    limits: Mapping[str, Limit] = field(default_factory=dict)
    # A question's model calls and waits together stay under this (nginx gives up at 120 s).
    question_seconds: float = 100.0

    @classmethod
    def from_yaml(cls, path: Path) -> "GatewayConfig":
        with path.open(encoding="utf-8") as f:
            raw: dict[str, Any] = yaml.safe_load(f) or {}
        limits = {str(name): Limit(**(v or {})) for name, v in (raw.get("limits") or {}).items()}
        return cls(limits, float(raw.get("question_seconds", 100.0)))


@dataclass
class _Bucket:
    limit: Limit
    calls: deque[tuple[float, int]] = field(default_factory=deque)  # (time, tokens), last minute
    day: str = ""
    day_calls: int = 0
    rest_until: float = 0.0
    rest_reason: str = ""
    failures: int = 0  # in a row
    answered: int = 0  # since the start
    failed: int = 0


class LimitBook:
    def __init__(
        self,
        limits: Mapping[str, Limit] | None = None,
        store: DayCounter | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limits = dict(limits or {})
        self._store = store
        self._clock = clock
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def bucket_of(self, model_id: str) -> str:
        """The limit that applies: the model's own if listed, else its provider's."""
        return model_id if model_id in self._limits else model_id.split("/", 1)[0]

    def acquire(self, models: Sequence[tuple[int, str]], tokens: int) -> tuple[str | None, float]:
        """Take a slot for one call. `models` are (tier, model id); the lowest tier with room
        wins, and within a tier the one with most room. Returns (model id, 0), or
        (None, seconds until one has room), or (None, NEVER)."""
        with self._lock:
            now = self._clock()
            open_: list[tuple[int, float, int, str]] = []
            soonest = NEVER
            for order, (tier, model_id) in enumerate(models):
                bucket = self._bucket(self.bucket_of(model_id), now)
                wait = self._wait(bucket, tokens, now)
                if wait <= 0:
                    open_.append((tier, self._fullness(bucket), order, model_id))
                else:
                    soonest = min(soonest, wait)
            if not open_:
                return None, soonest
            chosen = min(open_)[3]
            name = self.bucket_of(chosen)
            bucket = self._buckets[name]
            bucket.calls.append((now, tokens))
            bucket.day_calls += 1
            day = bucket.day
        self._store_call(name, day)
        return chosen, 0.0

    def succeeded(self, model_id: str) -> None:
        with self._lock:
            bucket = self._bucket(self.bucket_of(model_id), self._clock())
            bucket.failures = 0
            bucket.answered += 1

    def limited(self, model_id: str, message: str) -> None:
        """The provider said "limit reached": rest it for as long as it asked."""
        seconds, reason = rest_after_limit(message)
        self.rest(model_id, seconds, reason)

    def failed(self, model_id: str) -> None:
        """A timeout or server error: rest the bucket after three in a row."""
        with self._lock:
            now = self._clock()
            bucket = self._bucket(self.bucket_of(model_id), now)
            bucket.failures += 1
            bucket.failed += 1
            if bucket.failures >= 3:
                bucket.failures = 0
                bucket.rest_until, bucket.rest_reason = now + 30.0, "failing"

    def rest(self, model_id: str, seconds: float, reason: str) -> None:
        with self._lock:
            now = self._clock()
            bucket = self._bucket(self.bucket_of(model_id), now)
            bucket.failed += 1
            bucket.rest_until, bucket.rest_reason = max(bucket.rest_until, now + seconds), reason
        _log.warning("model_resting", model=model_id, seconds=round(seconds), reason=reason)

    def snapshot(self, model_ids: Sequence[str]) -> list[dict[str, Any]]:
        """Counts for the operator's status page, one row per bucket."""
        rows = []
        with self._lock:
            now = self._clock()
            for name in dict.fromkeys(self.bucket_of(m) for m in model_ids):
                b = self._bucket(name, now)
                resting = max(0.0, b.rest_until - now)
                rows.append(
                    {
                        "name": name,
                        "minute_calls": len(b.calls),
                        "minute_limit": b.limit.per_minute,
                        "minute_tokens": sum(t for _, t in b.calls),
                        "token_limit": b.limit.tokens_per_minute,
                        "day_calls": b.day_calls,
                        "day_limit": b.limit.per_day,
                        "resting_seconds": round(resting),
                        "resting_reason": b.rest_reason if resting else "",
                        "answered": b.answered,
                        "failed": b.failed,
                    }
                )
        return rows

    # --- inside the lock ----------------------------------------------------------------

    def _bucket(self, name: str, now: float) -> _Bucket:
        bucket = self._buckets.get(name)
        if bucket is None:
            bucket = self._buckets[name] = _Bucket(self._limits.get(name, Limit()))
        while bucket.calls and bucket.calls[0][0] <= now - MINUTE:
            bucket.calls.popleft()
        today = _today()
        if bucket.day != today:
            bucket.day, bucket.day_calls = today, self._stored_calls(name, today)
        return bucket

    @staticmethod
    def _wait(bucket: _Bucket, tokens: int, now: float) -> float:
        limit, calls = bucket.limit, bucket.calls
        wait = bucket.rest_until - now
        if limit.per_day is not None and bucket.day_calls >= limit.per_day:
            return NEVER
        if limit.per_second and calls:
            wait = max(wait, calls[-1][0] + 1.0 / limit.per_second - now)
        if limit.per_minute is not None and len(calls) >= limit.per_minute:
            wait = max(wait, calls[-limit.per_minute][0] + MINUTE - now)
        if limit.tokens_per_minute is not None:
            if tokens > limit.tokens_per_minute:
                return NEVER  # too long a question for this model, whenever it is asked
            used = sum(t for _, t in calls)
            for at, spent in calls:
                if used + tokens <= limit.tokens_per_minute:
                    break
                used -= spent
                wait = max(wait, at + MINUTE - now)
        return wait

    @staticmethod
    def _fullness(bucket: _Bucket) -> float:
        limit = bucket.limit
        parts = [0.0]
        if limit.per_minute:
            parts.append(len(bucket.calls) / limit.per_minute)
        if limit.per_day:
            parts.append(bucket.day_calls / limit.per_day)
        return max(parts)

    # --- day counts in Redis: best effort, the provider has the last word ------------------

    def _stored_calls(self, name: str, day: str) -> int:
        if self._store is None:
            return 0
        try:
            return int(self._store.get(f"modelgw:{day}:{name}") or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _store_call(self, name: str, day: str) -> None:
        if self._store is None:
            return
        try:
            key = f"modelgw:{day}:{name}"
            self._store.incr(key)
            self._store.expire(key, 2 * 86400)
        except Exception:  # noqa: BLE001
            return


def _today() -> str:
    return (datetime.now(UTC) + _DAY_ZONE).date().isoformat()


_RETRY_IN = re.compile(r"try again in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", re.IGNORECASE)
_RETRY_DELAY = re.compile(r'"?retryDelay"?\s*:\s*"?([\d.]+)s', re.IGNORECASE)
_DAILY = re.compile(r"per ?day|\bRPD\b|\bTPD\b", re.IGNORECASE)


def rest_after_limit(message: str) -> tuple[float, str]:
    """(seconds to rest, reason) from a provider's "limit reached" text."""
    daily = _DAILY.search(message) is not None
    seconds = 0.0
    if (m := _RETRY_IN.search(message)) is not None:
        hours, minutes, secs = m.groups()
        seconds = int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(secs or 0)
    if not seconds and not daily and (m := _RETRY_DELAY.search(message)) is not None:
        seconds = float(m.group(1))
    if daily:
        # Google gives a short delay even when the whole day is used up: look again in an hour.
        return min(max(seconds, 60.0) if seconds else 3600.0, 3600.0), "day limit"
    return min(max(seconds, 2.0) if seconds else 20.0, 90.0), "minute limit"
