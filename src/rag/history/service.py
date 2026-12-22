"""Entry point of history/ (spec 014): `ChatHistory` saves, lists, renames, pins and deletes
a user's saved conversations, and gives the assistant the recent turns of an old one.

Only the website and the widget save history: the API saves a turn only when the request asks
for it (`save_history`), and the Telegram bot never does (FR-003).
"""

import uuid
from collections.abc import Sequence
from pathlib import Path

from rag.history.base import ConversationDetail, ConversationSummary, HistoryStore, SavedTurn
from rag.shared import Turn

TITLE_MAX_CHARS = 80
LIST_LIMIT = 100
SEARCH_MAX_CHARS = 100


def title_from(question: str) -> str:
    """A conversation's first title: its first question on one line, cut to 80 characters."""
    line = " ".join(question.split())
    if len(line) <= TITLE_MAX_CHARS:
        return line or "New chat"
    return line[: TITLE_MAX_CHARS - 1].rstrip() + "…"


def clean_title(title: str) -> str | None:
    """A user-given title on one line, or None if it is empty or too long."""
    line = " ".join(title.split())
    return line if 0 < len(line) <= TITLE_MAX_CHARS else None


class ChatHistory:
    def __init__(self, store: HistoryStore) -> None:
        self._store = store

    def save_turn(self, user_id: uuid.UUID, conversation_id: uuid.UUID, turn: SavedTurn) -> None:
        self._store.save_turn(user_id, conversation_id, title_from(turn.question), turn)

    def search(self, user_id: uuid.UUID, query: str | None = None) -> list[ConversationSummary]:
        needle = " ".join((query or "").split())[:SEARCH_MAX_CHARS] or None
        return self._store.search(user_id, needle, LIST_LIMIT)

    def get(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> ConversationDetail | None:
        return self._store.get(user_id, conversation_id)

    def update(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        title: str | None = None,
        pinned: bool | None = None,
    ) -> ConversationSummary | None:
        return self._store.update(user_id, conversation_id, title, pinned)

    def delete(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> bool:
        return self._store.delete(user_id, conversation_id)

    def recent_turns(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, limit: int
    ) -> Sequence[Turn]:
        """The last turns of a saved conversation, as conversation memory (FR-008)."""
        return [
            Turn(t.question, t.answer)
            for t in self._store.recent_turns(user_id, conversation_id, limit)
        ]


def build_chat_history(database_url: str, passwords_file: Path | None = None) -> ChatHistory:
    """The production history: Postgres as `rag_app`, every call in a `user_session` (RLS),
    on the user's own tenant database (spec 020)."""
    from rag.history.sql_store import SqlHistoryStore
    from rag.shared import app_databases, make_engine, user_session

    engine = (
        app_databases(database_url, passwords_file)
        if passwords_file is not None
        else make_engine(database_url)
    )
    return ChatHistory(SqlHistoryStore(lambda user_id: user_session(engine, user_id)))
