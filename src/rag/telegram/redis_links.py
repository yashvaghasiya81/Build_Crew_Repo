"""Linked chats in Redis (spec 006): `telegram:link:{chat_id}` → {token, session_id}, expiring
with the token. The chat id is only the key; the stored token is what identifies the user."""

import uuid
from typing import cast

import redis

from rag.telegram.base import Link

_PREFIX = "telegram:link:"


def _key(chat_id: int) -> str:
    return f"{_PREFIX}{chat_id}"


def _text(value: bytes | str) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else value


class RedisLinkStore:
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    @classmethod
    def from_url(cls, url: str) -> "RedisLinkStore":
        return cls(redis.Redis.from_url(url))

    def get(self, chat_id: int) -> Link | None:
        # The sync client returns a dict; the cast narrows redis-py's sync/async union type.
        fields = cast("dict[bytes, bytes]", self._client.hgetall(_key(chat_id)))
        if not fields:
            return None
        token = fields.get(b"token")
        session = fields.get(b"session_id")
        if token is None or session is None:
            return None
        return Link(token=_text(token), session_id=uuid.UUID(_text(session)))

    def save(self, chat_id: int, link: Link, ttl_seconds: int) -> None:
        key = _key(chat_id)
        pipe = self._client.pipeline()
        pipe.hset(key, mapping={"token": link.token, "session_id": str(link.session_id)})
        pipe.expire(key, ttl_seconds)
        pipe.execute()

    def set_session(self, chat_id: int, session_id: uuid.UUID) -> None:
        # HSET keeps the key's TTL, so /new does not extend the link.
        self._client.hset(_key(chat_id), "session_id", str(session_id))

    def delete(self, chat_id: int) -> None:
        self._client.delete(_key(chat_id))
