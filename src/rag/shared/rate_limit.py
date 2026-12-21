"""Per-user rate limit and daily token budget in Redis (product brief: "Rate limit").

- Requests: at most `requests_per_minute` per user per clock minute
  (`rl:req:{user_id}:{minute}`, expires after 2 minutes).
- Tokens: at most `tokens_per_day` model tokens per user per UTC day
  (`rl:tok:{user_id}:{yyyymmdd}`, expires after 2 days). A request is refused once the
  day's total has reached the budget; its own tokens are added after it finishes.

Keys carry only the user id from the token (security invariant 1). If Redis fails, the
check lets the request through (fail open) and logs a warning: this is cost control, and
access control does not depend on it.
"""

import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from rag.shared.logging import get_logger

_log = get_logger("rag.rate_limit")


class RateLimited(Exception):
    """The user is over a limit; `reason` is `requests` or `tokens` (never shown)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RateLimitConfig:
    enabled: bool = True
    requests_per_minute: int = 20
    tokens_per_day: int = 200_000

    @classmethod
    def from_yaml(cls, path: Path) -> "RateLimitConfig":
        with path.open(encoding="utf-8") as f:
            config: dict[str, Any] = yaml.safe_load(f) or {}
        r = config.get("rate_limit") or {}
        return cls(
            enabled=bool(r.get("enabled", cls.enabled)),
            requests_per_minute=int(r.get("requests_per_minute", cls.requests_per_minute)),
            tokens_per_day=int(r.get("tokens_per_day", cls.tokens_per_day)),
        )


class RateLimiter:
    def __init__(self, redis: Any, config: RateLimitConfig) -> None:
        self._redis = redis
        self._config = config

    @property
    def enabled(self) -> bool:
        return self._config.enabled

    def check(self, user_id: uuid.UUID, now: float | None = None) -> None:
        """Count one request; raise `RateLimited` if the user is over a limit."""
        if not self._config.enabled:
            return
        now = time.time() if now is None else now
        try:
            minute_key = f"rl:req:{user_id}:{int(now // 60)}"
            pipe = self._redis.pipeline()
            pipe.incr(minute_key)
            pipe.expire(minute_key, 120)
            pipe.get(_day_key(user_id, now))
            count, _, tokens = pipe.execute()
        except Exception:  # noqa: BLE001 - fail open: cost control, not access control
            _log.warning("rate_limit_unavailable", user_id=str(user_id))
            return
        if int(count) > self._config.requests_per_minute:
            raise RateLimited("requests")
        if int(tokens or 0) >= self._config.tokens_per_day:
            raise RateLimited("tokens")

    def add_tokens(self, user_id: uuid.UUID, tokens: int, now: float | None = None) -> None:
        if not self._config.enabled or tokens <= 0:
            return
        now = time.time() if now is None else now
        try:
            key = _day_key(user_id, now)
            pipe = self._redis.pipeline()
            pipe.incrby(key, tokens)
            pipe.expire(key, 2 * 86_400)
            pipe.execute()
        except Exception:  # noqa: BLE001 - a failed count never fails the answer
            _log.warning("rate_limit_unavailable", user_id=str(user_id))


def _day_key(user_id: uuid.UUID, now: float) -> str:
    return f"rl:tok:{user_id}:{time.strftime('%Y%m%d', time.gmtime(now))}"
