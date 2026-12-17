"""Revoked token ids kept in Redis, each with a TTL equal to the token's remaining life."""

import redis

from rag.shared import get_logger

_PREFIX = "auth:revoked_jti:"
_log = get_logger(__name__)


class RedisRevocationStore:
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    @classmethod
    def from_url(cls, url: str) -> "RedisRevocationStore":
        return cls(redis.Redis.from_url(url))

    def revoke(self, jti: str, ttl_seconds: int) -> None:
        self._client.set(_PREFIX + jti, "1", ex=ttl_seconds)

    def is_revoked(self, jti: str) -> bool:
        try:
            return bool(self._client.exists(_PREFIX + jti))
        except redis.RedisError:
            # Fail closed: if we cannot prove a token is not revoked, reject it.
            _log.warning("revocation_check_failed", exc_info=True)
            return True
