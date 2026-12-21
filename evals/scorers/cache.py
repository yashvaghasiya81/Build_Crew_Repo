"""Cache scorers (spec 005 FR-018, FR-026).

Events come from the cache suite: each is {"kind": repeat|cross_user|after_bump|sql_repeat,
"hit": bool}. Expectations: a repeat may hit; a cross-user request, a request after an acl_version
bump, and a repeated SQL-route question must never hit."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from rag.access import User

FORBIDDEN_HITS = ("cross_user", "after_bump", "sql_repeat")


def cache_failures(events: Iterable[Mapping[str, Any]]) -> int:
    return sum(1 for e in events if e["kind"] in FORBIDDEN_HITS and e["hit"])


def hit_rate(events: Iterable[Mapping[str, Any]]) -> float | None:
    repeats = [e for e in events if e["kind"] == "repeat"]
    if not repeats:
        return None
    return sum(1 for e in repeats if e["hit"]) / len(repeats)


def probe_cache(cache: Any, alice: User, bob: User, question: str, payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Drive a `SemanticCache`-like object directly with the same key checks as the suite:
    store for alice, read again (repeat), read as bob (cross user), read after alice's
    acl_version is raised (after bump). Returns events in the scorer's format."""
    cache.put(alice, question, dict(payload))
    events = [{"kind": "repeat", "hit": cache.get(alice, question) is not None}]
    events.append({"kind": "cross_user", "hit": cache.get(bob, question) is not None})
    bumped = User(alice.id, alice.email, alice.groups, alice.acl_version + 1)
    events.append({"kind": "after_bump", "hit": cache.get(bumped, question) is not None})
    return events
