"""Assistant (specs 003, 004): the one flow that calls guardrail, routing, retrieval, sql
and generation.

Other modules (the API) import only from here; the saved chat history (spec 014) is
re-exported here so the API reaches it through the assistant too.
"""

from rag.assistant import responses
from rag.assistant.base import (
    AnswerStep,
    AuditWriter,
    ChatBusy,
    ChatFailed,
    ChatResult,
    ConversationStore,
    DataStep,
    InputGuard,
    IntentStep,
    OutputGuard,
    ResponseKind,
    RetrieveStep,
    RouteTaken,
)
from rag.assistant.factory import build_chat_assistant
from rag.assistant.history_memory import HistoryBackedConversation
from rag.assistant.redis_conversation import RedisConversationStore
from rag.assistant.service import ChatAssistant, DbAuditWriter
from rag.history import (
    ChatHistory,
    ConversationSummary,
    SavedTurn,
    build_chat_history,
    clean_title,
)

__all__ = [
    "AnswerStep",
    "AuditWriter",
    "ChatAssistant",
    "ChatBusy",
    "ChatFailed",
    "ChatHistory",
    "ChatResult",
    "ConversationStore",
    "ConversationSummary",
    "DataStep",
    "DbAuditWriter",
    "HistoryBackedConversation",
    "InputGuard",
    "IntentStep",
    "OutputGuard",
    "RedisConversationStore",
    "ResponseKind",
    "RetrieveStep",
    "RouteTaken",
    "SavedTurn",
    "build_chat_assistant",
    "build_chat_history",
    "clean_title",
    "responses",
]
