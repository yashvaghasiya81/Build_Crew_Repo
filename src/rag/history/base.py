"""Contracts of chat history (spec 014): what is saved, what is listed, and the store Protocol.

A conversation belongs to one user and is always addressed as (user_id, conversation_id):
no method takes a conversation id without the owner's id (FR-005).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from rag.shared import Citation


@dataclass(frozen=True)
class SavedTurn:
    """One question and the guarded answer the user was shown (FR-001)."""

    question: str
    answer: str
    kind: str
    note: str | None = None
    citations: tuple[Citation, ...] = ()
    created_at: datetime | None = None


@dataclass(frozen=True)
class ConversationSummary:
    id: uuid.UUID
    title: str
    pinned: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ConversationDetail:
    summary: ConversationSummary
    turns: tuple[SavedTurn, ...] = field(default_factory=tuple)


class HistoryStore(Protocol):
    def save_turn(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, title: str, turn: SavedTurn
    ) -> None:
        """Append `turn`; create the conversation with `title` if it does not exist yet."""
        ...

    def search(
        self, user_id: uuid.UUID, query: str | None, limit: int
    ) -> list[ConversationSummary]:
        """The user's conversations, pinned first, then most recently updated."""
        ...

    def get(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> ConversationDetail | None: ...

    def recent_turns(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, limit: int
    ) -> Sequence[SavedTurn]:
        """The last `limit` turns, oldest first."""
        ...

    def update(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        title: str | None,
        pinned: bool | None,
    ) -> ConversationSummary | None: ...

    def delete(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> bool: ...
