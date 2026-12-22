"""Builds the production chat pipeline from settings (spec 003, spec 004).

Lives in `assistant/` because only the assistant may combine the layers (module
convention); the API calls `build_chat_assistant(settings)` once at startup.
"""

import os
import uuid
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from rag.assistant.base import ConversationStore
from rag.assistant.history_memory import HistoryBackedConversation
from rag.assistant.redis_conversation import RedisConversationStore
from rag.assistant.service import ChatAssistant, DbAuditWriter
from rag.cache import build_cache
from rag.generation import AnswerWriter
from rag.guardrail import build_guardrail
from rag.history import ChatHistory
from rag.retrieval import PgChunkSearch, RetrievalConfig, Retriever, build_reranker
from rag.routing import IntentRouter, load_confidence_threshold
from rag.shared import (
    AdkBackend,
    GatewayConfig,
    LimitBook,
    ModelRouter,
    Settings,
    app_databases,
    check_model_ids,
    get_embedder,
    load_model_routes,
    load_timeouts,
    user_session,
)
from rag.sql import AdkQueryWriter, build_data_route

# Every task the production pipeline calls (FR-041; spec 004 FR-081).
LLM_TASKS = ("intent", "answer", "sql")

_PROVIDER_KEYS = {
    "gemini_api_key": "GEMINI_API_KEY",
    "groq_api_key": "GROQ_API_KEY",
    "mistral_api_key": "MISTRAL_API_KEY",
    "nvidia_nim_api_key": "NVIDIA_NIM_API_KEY",
    "anthropic_api_key": "ANTHROPIC_API_KEY",
}


def export_provider_keys(settings: Settings) -> None:
    """LiteLLM reads keys from the environment; copy any set in `.env` there (never log)."""
    for field_name, env_name in _PROVIDER_KEYS.items():
        secret = getattr(settings, field_name)
        if secret is not None and not os.environ.get(env_name):
            os.environ[env_name] = secret.get_secret_value()


def _conversation_config(rag_config: Path) -> tuple[int, int]:
    with rag_config.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    conv = config.get("conversation") or {}
    return int(conv.get("turns", 6)), int(conv.get("ttl_seconds", 1800))


def build_chat_assistant(settings: Settings, history: ChatHistory | None = None) -> ChatAssistant:
    """`history`, when given, backs conversation memory for reopened chats (spec 014 FR-008)."""
    check_model_ids(LLM_TASKS, settings.models_config)
    export_provider_keys(settings)

    import redis

    # The rag_app login (RLS applies); spec 020: each user's own tenant database.
    engine = app_databases(settings.database_url, settings.tenant_db_passwords_file)

    def sessions(user_id: uuid.UUID) -> AbstractContextManager[Session]:
        return user_session(engine, user_id)

    store = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2)
    gateway = GatewayConfig.from_yaml(settings.model_gateway_config)
    backend = AdkBackend()
    router = ModelRouter(
        load_model_routes(settings.models_config),
        backend,
        timeouts=load_timeouts(settings.rag_config),
        limits=LimitBook(gateway.limits, store),
        question_seconds=gateway.question_seconds,
    )
    retrieval_config = RetrievalConfig.from_yaml(settings.rag_config)
    guardrail = build_guardrail(settings.guardrail_config)
    turns, ttl = _conversation_config(settings.rag_config)
    embedder = get_embedder()
    # Load the models now, at startup, so the first question does not pay for it.
    embedder.embed(["warm up"])
    guardrail.warm()
    backend.warm()
    reranker = build_reranker(settings.rag_config)
    if reranker is not None:
        reranker.warm()

    conversation: ConversationStore = RedisConversationStore(
        redis.Redis.from_url(settings.redis_url, decode_responses=True), turns, ttl
    )
    if history is not None:
        conversation = HistoryBackedConversation(conversation, history, turns)

    return ChatAssistant(
        input_guard=guardrail,
        intent=IntentRouter(router, load_confidence_threshold(settings.rag_config)),
        retriever=Retriever(
            sessions,
            PgChunkSearch(retrieval_config),
            embedder,
            retrieval_config,
            reranker=reranker,
        ),
        answerer=AnswerWriter(router, retrieval_config.excerpt_chars),
        output_guard=guardrail,
        audit=DbAuditWriter(sessions),
        conversation=conversation,
        data_route=build_data_route(engine, AdkQueryWriter(router), settings.rag_config),
        cache=build_cache(settings.rag_config, settings.redis_url, embedder),
        question_seconds=gateway.question_seconds,
        model_status=router.status,
        names_other_person=guardrail.names_other_person,
    )
