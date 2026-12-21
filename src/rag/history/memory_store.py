"""In-memory chat history (tests and local runs without Postgres). Same rules as the SQL store:
every conversation is keyed by (user_id, conversation_id)."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime

from rag.history.base import ConversationDetail, ConversationSummary, SavedTurn

Key = tuple[uuid.UUID, uuid.UUID]


class InMemoryHistoryStore:
    def __init__(self) -> None:
        self._summaries: dict[Key, ConversationSummary] = {}
        self._turns: dict[Key, list[SavedTurn]] = {}

    def save_turn(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, title: str, turn: SavedTurn
    ) -> None:
        key = (user_id, conversation_id)
        now = datetime.now(UTC)
        current = self._summaries.get(key)
        if current is None:
            current = ConversationSummary(conversation_id, title, False, now, now)
        self._summaries[key] = replace(current, updated_at=now)
        self._turns.setdefault(key, []).append(replace(turn, created_at=now))

    def search(
        self, user_id: uuid.UUID, query: str | None, limit: int
    ) -> list[ConversationSummary]:
        needle = (query or "").lower()
        found = [
            s
            for (uid, cid), s in self._summaries.items()
            if uid == user_id
            and (
                not needle
                or needle in s.title.lower()
                or any(
                    needle in t.question.lower() or needle in t.answer.lower()
                    for t in self._turns.get((uid, cid), [])
                )
            )
        ]
        found.sort(key=lambda s: (s.pinned, s.updated_at), reverse=True)
        return found[:limit]

    def get(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> ConversationDetail | None:
        key = (user_id, conversation_id)
        summary = self._summaries.get(key)
        if summary is None:
            return None
        return ConversationDetail(summary, tuple(self._turns.get(key, [])))

    def recent_turns(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, limit: int
    ) -> list[SavedTurn]:
        return list(self._turns.get((user_id, conversation_id), [])[-limit:])

    def update(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        title: str | None,
        pinned: bool | None,
    ) -> ConversationSummary | None:
        key = (user_id, conversation_id)
        current = self._summaries.get(key)
        if current is None:
            return None
        updated = replace(
            current,
            title=current.title if title is None else title,
            pinned=current.pinned if pinned is None else pinned,
        )
        self._summaries[key] = updated
        return updated

    def delete(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> bool:
        key = (user_id, conversation_id)
        self._turns.pop(key, None)
        return self._summaries.pop(key, None) is not None
