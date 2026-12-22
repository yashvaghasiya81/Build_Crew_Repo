"""Semantic answer cache in Redis (spec 003 FR-051 – FR-055).

Keys always carry the tenant, the user id and that user's `acl_version` (security invariant 2,
spec 015 FR-007):

- `cache:{tenant_id}:{user_id}:{acl_version}:{entry_id}`: hash with `emb` (JSON vector) and `payload`
  (JSON), expiring after the TTL (FR-055).
- `cacheidx:{tenant_id}:{user_id}:{acl_version}`: list of entry ids, oldest first, capped at
  `max_entries_per_user`.

A different user or a raised `acl_version` reads a different key space, so it can never be
served an older entry (FR-052, FR-053). Vectors are L2-normalised, so cosine = dot product.
"""

import json
import uuid
from typing import Any

from rag.access import User
from rag.cache.base import Payload
from rag.shared import Embedder


def _prefix(user: User) -> str:
    return f"{user.tenant_id}:{user.id}:{user.acl_version}"


def entry_key(user: User, entry_id: str) -> str:
    return f"cache:{_prefix(user)}:{entry_id}"


def index_key(user: User) -> str:
    return f"cacheidx:{_prefix(user)}"


class RedisSemanticCache:
    def __init__(
        self,
        redis: Any,
        embedder: Embedder,
        similarity_threshold: float = 0.95,
        ttl_seconds: int = 3600,
        max_entries_per_user: int = 200,
    ) -> None:
        self._redis = redis
        self._embedder = embedder
        self._threshold = similarity_threshold
        self._ttl = ttl_seconds
        self._max = max_entries_per_user

    def get(self, user: User, question: str) -> Payload | None:
        ids = self._redis.lrange(index_key(user), 0, -1)
        if not ids:
            return None
        qvec = self._embedder.embed([question])[0]
        pipe = self._redis.pipeline()
        for entry_id in ids:
            pipe.hmget(entry_key(user, entry_id), "emb", "payload")
        best: tuple[float, str] | None = None
        for emb, payload in pipe.execute():
            if emb is None or payload is None:
                continue  # expired
            try:
                score = sum(a * b for a, b in zip(qvec, json.loads(emb), strict=True))
            except (ValueError, TypeError):
                continue  # a damaged entry is skipped, never trusted
            if score >= self._threshold and (best is None or score > best[0]):
                best = (score, payload)
        if best is None:
            return None
        try:
            data = json.loads(best[1])
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def put(self, user: User, question: str, payload: Payload) -> None:
        qvec = self._embedder.embed([question])[0]
        entry_id = uuid.uuid4().hex
        key, idx = entry_key(user, entry_id), index_key(user)
        pipe = self._redis.pipeline()
        pipe.hset(key, mapping={"emb": json.dumps(qvec), "payload": json.dumps(payload)})
        pipe.expire(key, self._ttl)
        pipe.rpush(idx, entry_id)
        pipe.expire(idx, self._ttl)
        pipe.execute()
        # Keep at most `max_entries_per_user`: drop the oldest.
        while self._redis.llen(idx) > self._max:
            oldest = self._redis.lpop(idx)
            if oldest is None:
                break
            self._redis.delete(entry_key(user, oldest))
