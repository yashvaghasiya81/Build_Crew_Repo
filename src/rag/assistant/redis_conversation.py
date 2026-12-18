"""Conversation memory in Redis (spec 003 FR-042 – FR-045).

Key `conv:{user_id}:{session_id}`: the user id is always part of the key, so a session id
sent by another user finds nothing (FR-044). Each entry is one turn as JSON `{q, a}` holding
the guarded (masked) question and answer, kept to the last N turns, with a TTL refreshed
on every append.
"""

import json
import uuid
from typing import Any

from rag.shared import Turn


def conversation_key(user_id: uuid.UUID, session_id: uuid.UUID) -> str:
    return f"conv:{user_id}:{session_id}"


class RedisConversationStore:
    def __init__(self, redis: Any, turns: int = 6, ttl_seconds: int = 1800) -> None:
        self._redis = redis
        self._turns = turns
        self._ttl = ttl_seconds

    def load(self, user_id: uuid.UUID, session_id: uuid.UUID) -> list[Turn]:
        raw = self._redis.lrange(conversation_key(user_id, session_id), -self._turns, -1)
        turns = []
        for item in raw:
            try:
                data = json.loads(item)
                turns.append(Turn(question=str(data["q"]), answer=str(data["a"])))
            except (ValueError, KeyError, TypeError):
                continue  # a damaged entry is skipped, never trusted
        return turns

    def append(self, user_id: uuid.UUID, session_id: uuid.UUID, turn: Turn) -> None:
        key = conversation_key(user_id, session_id)
        pipe = self._redis.pipeline()
        pipe.rpush(key, json.dumps({"q": turn.question, "a": turn.answer}))
        pipe.ltrim(key, -self._turns, -1)
        pipe.expire(key, self._ttl)
        pipe.execute()
