"""In-memory stores for tests and local development without Postgres or Redis."""

import time
import uuid

from rag.access.base import UserRecord


def normalize_email(email: str) -> str:
    return email.strip().lower()


class InMemoryUserGroupStore:
    def __init__(self) -> None:
        self._users: dict[uuid.UUID, UserRecord] = {}
        self._groups: dict[uuid.UUID, set[uuid.UUID]] = {}

    def add_user(
        self, user_id: uuid.UUID, email: str, password_hash: str, acl_version: int = 0
    ) -> None:
        self._users[user_id] = UserRecord(
            user_id, normalize_email(email), password_hash, acl_version
        )
        self._groups.setdefault(user_id, set())

    def delete_user(self, user_id: uuid.UUID) -> None:
        self._users.pop(user_id, None)
        self._groups.pop(user_id, None)

    def add_to_group(self, user_id: uuid.UUID, group_id: uuid.UUID) -> None:
        self._groups.setdefault(user_id, set()).add(group_id)

    def remove_from_group(self, user_id: uuid.UUID, group_id: uuid.UUID) -> None:
        self._groups.get(user_id, set()).discard(group_id)

    def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        return self._users.get(user_id)

    def get_user_by_email(self, email: str) -> UserRecord | None:
        wanted = normalize_email(email)
        return next((u for u in self._users.values() if u.email == wanted), None)

    def get_groups(self, user_id: uuid.UUID) -> frozenset[uuid.UUID]:
        return frozenset(self._groups.get(user_id, set()))


class InMemoryRevocationStore:
    def __init__(self) -> None:
        self._revoked: dict[str, float] = {}

    def revoke(self, jti: str, ttl_seconds: int) -> None:
        self._revoked[jti] = time.monotonic() + ttl_seconds

    def is_revoked(self, jti: str) -> bool:
        expires = self._revoked.get(jti)
        if expires is None:
            return False
        if time.monotonic() >= expires:
            del self._revoked[jti]  # the token itself has expired by now
            return False
        return True
