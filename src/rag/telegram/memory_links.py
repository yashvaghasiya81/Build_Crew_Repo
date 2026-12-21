"""In-memory linked chats for tests (no TTL: tests do not wait for expiry)."""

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
            self._links[chat_id] = Link(token=current.token, session_id=session_id)

    def delete(self, chat_id: int) -> None:
        self._links.pop(chat_id, None)
