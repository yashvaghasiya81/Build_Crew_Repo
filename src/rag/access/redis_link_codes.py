"""Link codes in Redis (spec 006): one key per code, expiring on its own; redeemed with GETDEL."""

import uuid

import redis

_PREFIX = "telegram:link_code:"


class RedisLinkCodeStore:
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    @classmethod
    def from_url(cls, url: str) -> "RedisLinkCodeStore":
        return cls(redis.Redis.from_url(url))

    def put(self, key: str, user_id: uuid.UUID, ttl_seconds: int) -> None:
        self._client.set(_PREFIX + key, str(user_id), ex=ttl_seconds)

    def take(self, key: str) -> uuid.UUID | None:
        # GETDEL is atomic: two concurrent redeems of the same code cannot both succeed.
        raw = self._client.getdel(_PREFIX + key)
        if raw is None:
            return None
        return uuid.UUID(raw.decode("ascii") if isinstance(raw, bytes) else str(raw))
