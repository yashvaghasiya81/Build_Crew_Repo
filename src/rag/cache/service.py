"""Entry point of cache/: `build_cache(rag_config, redis_url, embedder)`.

Returns `NullCache` when `cache.enabled` is false (the default), so the assistant always
has a cache object and never branches on configuration.
"""

from pathlib import Path
from typing import Any

import yaml

from rag.access import User
from rag.cache.base import Payload, SemanticCache
from rag.cache.redis_cache import RedisSemanticCache
from rag.shared import Embedder


class NullCache:
    """The cache when disabled: never hits, stores nothing."""

    def get(self, user: User, question: str) -> Payload | None:
        return None

    def put(self, user: User, question: str, payload: Payload) -> None:
        return None


def build_cache(rag_config: Path, redis_url: str, embedder: Embedder) -> SemanticCache:
    with rag_config.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    c = config.get("cache") or {}
    if not c.get("enabled", False):
        return NullCache()
    import redis

    return RedisSemanticCache(
        redis.Redis.from_url(redis_url, decode_responses=True),
        embedder,
        similarity_threshold=float(c.get("similarity_threshold", 0.95)),
        ttl_seconds=int(c.get("ttl_seconds", 3600)),
        max_entries_per_user=int(c.get("max_entries_per_user", 200)),
    )
