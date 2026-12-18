"""Assistant (specs 003, 004): the one flow that calls guardrail, routing, retrieval, sql
and generation.

Other modules (the API) import only from here.
"""

from rag.assistant import responses
from rag.assistant.base import (
    AnswerStep,
    AuditWriter,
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
from rag.assistant.redis_conversation import RedisConversationStore
from rag.assistant.service import ChatAssistant, DbAuditWriter

__all__ = [
    "AnswerStep",
    "AuditWriter",
    "ChatAssistant",
    "ChatFailed",
    "ChatResult",
    "ConversationStore",
    "DataStep",
    "DbAuditWriter",
    "InputGuard",
    "IntentStep",
    "OutputGuard",
    "RedisConversationStore",
    "ResponseKind",
    "RetrieveStep",
    "RouteTaken",
    "build_chat_assistant",
    "responses",
]
