"""Cache contract (spec 003 US7): a per-user semantic answer cache.

The cache holds a JSON-safe payload (the guarded answer and its citations); the assistant
decides what may be stored (FR-054) and turns a payload back into a response.
"""

from typing import Any, Protocol

from rag.access import User

Payload = dict[str, Any]


class SemanticCache(Protocol):
    def get(self, user: User, question: str) -> Payload | None:
        """An entry for this user and `acl_version` whose question is similar enough, else None."""
        ...

    def put(self, user: User, question: str, payload: Payload) -> None: ...
