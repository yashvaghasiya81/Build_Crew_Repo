"""In-memory linked chats for tests (no TTL: tests do not wait for expiry)."""

import dataclasses
import uuid

from rag.telegram.base import Link


class InMemoryLinkStore:
    def __init__(self) -> None:
        self._links: dict[int, Link] = {}

    def get(self, chat_id: int) -> Link | None:
        return self._links.get(chat_id)

    def save(self, chat_id: int, link: Link, ttl_seconds: int) -> None:
        self._links[chat_id] = link

    def set_session(self, chat_id: int, session_id: uuid.UUID) -> None:
        current = self._links.get(chat_id)
        if current is not None:
            self._links[chat_id] = dataclasses.replace(current, session_id=session_id)

    def set_token(self, chat_id: int, token: str, expires_at: float) -> None:
        current = self._links.get(chat_id)
        if current is not None:
            self._links[chat_id] = dataclasses.replace(
                current, token=token, token_expires_at=expires_at
            )

    def delete(self, chat_id: int) -> None:
        self._links.pop(chat_id, None)
