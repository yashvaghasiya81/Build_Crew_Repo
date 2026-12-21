"""Link codes and bot links in Redis (spec 006).

Link codes: one key per code, expiring on its own; redeemed with GETDEL.
Bot links: one key per link token hash, expiring 24 hours after the redeem (FR-019).
"""

import uuid

import redis

_PREFIX = "telegram:link_code:"
_BOT_LINK_PREFIX = "telegram:bot_link:"


def _uuid(raw: object) -> uuid.UUID:
    return uuid.UUID(raw.decode("ascii") if isinstance(raw, bytes) else str(raw))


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
        return _uuid(raw)


class RedisBotLinkStore:
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    @classmethod
    def from_url(cls, url: str) -> "RedisBotLinkStore":
        return cls(redis.Redis.from_url(url))

    def put(self, key: str, user_id: uuid.UUID, ttl_seconds: int) -> None:
        self._client.set(_BOT_LINK_PREFIX + key, str(user_id), ex=ttl_seconds)

    def get(self, key: str) -> uuid.UUID | None:
        # A plain GET never touches the TTL, so use does not extend the link.
        raw = self._client.get(_BOT_LINK_PREFIX + key)
        if raw is None:
            return None
        return _uuid(raw)

    def delete(self, key: str) -> None:
        self._client.delete(_BOT_LINK_PREFIX + key)
