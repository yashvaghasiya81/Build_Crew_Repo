"""Conversation memory that falls back to saved history (spec 014 FR-008).

Redis keeps the last turns for 30 minutes. When a user reopens an older saved conversation on
the website or in the widget, Redis has nothing, so the last turns come from the saved history
instead, and a follow-up still has its context. Telegram sessions are never saved, so for them
this behaves exactly like Redis alone.
"""

import uuid

from rag.assistant.base import ConversationStore
from rag.history import ChatHistory
from rag.shared import Turn, get_logger

_log = get_logger("rag.assistant.history_memory")


class HistoryBackedConversation:
    def __init__(self, live: ConversationStore, history: ChatHistory, turns: int) -> None:
        self._live = live
        self._history = history
        self._turns = turns

    def load(self, user_id: uuid.UUID, session_id: uuid.UUID) -> list[Turn]:
        turns = self._live.load(user_id, session_id)
        if turns:
            return turns
        try:
            return list(self._history.recent_turns(user_id, session_id, self._turns))
        except Exception:  # noqa: BLE001 - history is a convenience, never fails the question
            _log.warning("history_memory_unavailable")
            return []

    def append(self, user_id: uuid.UUID, session_id: uuid.UUID, turn: Turn) -> None:
        self._live.append(user_id, session_id, turn)
