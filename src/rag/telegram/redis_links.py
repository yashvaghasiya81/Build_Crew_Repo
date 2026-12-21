"""Linked chats in Redis (spec 006): `telegram:link:{chat_id}` → {token, token_expires_at,
link_token, session_id}, expiring with the link (24 h, FR-019). The chat id is only the key; the
stored tokens are what identify the user. A record without a link token reads as unlinked."""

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
        link_token = fields.get(b"link_token")
        expires_at = fields.get(b"token_expires_at")
        if token is None or session is None or link_token is None or expires_at is None:
            return None
        return Link(
            token=_text(token),
            session_id=uuid.UUID(_text(session)),
            link_token=_text(link_token),
            token_expires_at=float(_text(expires_at)),
        )

    def save(self, chat_id: int, link: Link, ttl_seconds: int) -> None:
        key = _key(chat_id)
        pipe = self._client.pipeline()
        pipe.hset(
            key,
            mapping={
                "token": link.token,
                "session_id": str(link.session_id),
                "link_token": link.link_token,
                "token_expires_at": str(link.token_expires_at),
            },
        )
        pipe.expire(key, ttl_seconds)
        pipe.execute()

    def set_session(self, chat_id: int, session_id: uuid.UUID) -> None:
        # HSET keeps the key's TTL, so /new does not extend the link.
        self._client.hset(_key(chat_id), "session_id", str(session_id))

    def set_token(self, chat_id: int, token: str, expires_at: float) -> None:
        # HSET keeps the key's TTL, so a renewal does not extend the link (FR-019).
        self._client.hset(
            _key(chat_id), mapping={"token": token, "token_expires_at": str(expires_at)}
        )

    def delete(self, chat_id: int) -> None:
        self._client.delete(_key(chat_id))
