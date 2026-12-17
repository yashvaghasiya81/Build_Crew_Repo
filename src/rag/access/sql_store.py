"""UserGroupStore backed by the `users`, `groups` and `user_groups` tables.

Every call runs a fresh query, so a group change in the database is seen on the very next
request. `rag_app` has SELECT on these three tables (migration 0001); they have no RLS.
"""

import uuid

from sqlalchemy import Engine, text

from rag.access.base import UserRecord
from rag.access.memory_store import normalize_email

_USER_COLS = "id, email, password_hash, acl_version"


class SqlUserGroupStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def _one_user(self, where: str, params: dict[str, object]) -> UserRecord | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(f"SELECT {_USER_COLS} FROM users WHERE {where}"), params
            ).one_or_none()
        if row is None:
            return None
        return UserRecord(row.id, row.email, row.password_hash, row.acl_version)

    def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        return self._one_user("id = :id", {"id": user_id})

    def get_user_by_email(self, email: str) -> UserRecord | None:
        return self._one_user("lower(email) = :email", {"email": normalize_email(email)})

    def get_groups(self, user_id: uuid.UUID) -> frozenset[uuid.UUID]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text("SELECT group_id FROM user_groups WHERE user_id = :id"), {"id": user_id}
            ).scalars()
            return frozenset(rows)
