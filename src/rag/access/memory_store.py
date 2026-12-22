"""In-memory stores for tests and local development without Postgres or Redis."""

import time
import uuid
from collections.abc import Callable

from rag.access.base import TenantInfo, UserRecord
from rag.shared import CUBEGLE_SLUG, CUBEGLE_TENANT_ID


def normalize_email(email: str) -> str:
    return email.strip().lower()


class InMemoryUserGroupStore:
    def __init__(self) -> None:
        self._users: dict[uuid.UUID, UserRecord] = {}
        self._groups: dict[uuid.UUID, set[uuid.UUID]] = {}
        self._tenants: dict[str, uuid.UUID] = {CUBEGLE_SLUG: CUBEGLE_TENANT_ID}
        self._suspended: set[uuid.UUID] = set()
        self._issuers: dict[uuid.UUID, str | None] = {}
        self._subjects: dict[uuid.UUID, str] = {}

    def add_tenant(self, slug: str, tenant_id: uuid.UUID, oidc_issuer: str | None = None) -> None:
        self._tenants[slug] = tenant_id
        self._issuers[tenant_id] = oidc_issuer

    def get_tenant_by_widget_key(self, key: str) -> TenantInfo | None:
        return None

    def get_tenant(self, slug: str) -> TenantInfo | None:
        tid = self._tenants.get(slug)
        if tid is None:
            return None
        status = "suspended" if tid in self._suspended else "active"
        return TenantInfo(tid, slug, slug.title(), status, self._issuers.get(tid))

    def get_user_by_subject(self, tenant_id: uuid.UUID, subject: str) -> UserRecord | None:
        for user_id, sub in self._subjects.items():
            record = self._users.get(user_id)
            if sub == subject and record is not None and record.tenant_id == tenant_id:
                return self._with_status(record)
        return None

    def link_subject(self, user_id: uuid.UUID, subject: str) -> bool:
        if user_id not in self._users or user_id in self._subjects:
            return False
        self._subjects[user_id] = subject
        return True

    def suspend_tenant(self, tenant_id: uuid.UUID) -> None:
        self._suspended.add(tenant_id)

    def add_user(
        self,
        user_id: uuid.UUID,
        email: str,
        password_hash: str | None,
        acl_version: int = 0,
        tenant_id: uuid.UUID = CUBEGLE_TENANT_ID,
        role: str = "member",
        disabled: bool = False,
    ) -> None:
        self._users[user_id] = UserRecord(
            user_id,
            normalize_email(email),
            password_hash,
            acl_version,
            tenant_id,
            role=role,
            disabled=disabled,
        )
        self._groups.setdefault(user_id, set())

    def delete_user(self, user_id: uuid.UUID) -> None:
        self._users.pop(user_id, None)
        self._groups.pop(user_id, None)

    def add_to_group(self, user_id: uuid.UUID, group_id: uuid.UUID) -> None:
        self._groups.setdefault(user_id, set()).add(group_id)

    def remove_from_group(self, user_id: uuid.UUID, group_id: uuid.UUID) -> None:
        self._groups.get(user_id, set()).discard(group_id)

    def _with_status(self, record: UserRecord | None) -> UserRecord | None:
        if record is None:
            return None
        active = record.tenant_id not in self._suspended
        return UserRecord(
            record.id,
            record.email,
            record.password_hash,
            record.acl_version,
            record.tenant_id,
            active,
            record.role,
            record.disabled,
        )

    def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        return self._with_status(self._users.get(user_id))

    def get_user_by_email(
        self, email: str, tenant_id: uuid.UUID = CUBEGLE_TENANT_ID
    ) -> UserRecord | None:
        wanted = normalize_email(email)
        found = next(
            (u for u in self._users.values() if u.email == wanted and u.tenant_id == tenant_id),
            None,
        )
        return self._with_status(found)

    def tenant_id_for_slug(self, slug: str) -> uuid.UUID | None:
        return self._tenants.get(slug)

    def allowed_origins(self) -> frozenset[str]:
        return frozenset()

    def get_groups(self, user_id: uuid.UUID) -> frozenset[uuid.UUID]:
        return frozenset(self._groups.get(user_id, set()))


class InMemoryLinkCodeStore:
    """Link codes with expiry, for tests. `clock` returns seconds (tests pass a fake clock)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._codes: dict[str, tuple[uuid.UUID, float]] = {}

    def put(self, key: str, user_id: uuid.UUID, ttl_seconds: int) -> None:
        self._codes[key] = (user_id, self._clock() + ttl_seconds)

    def take(self, key: str) -> uuid.UUID | None:
        entry = self._codes.pop(key, None)  # pop = get and delete in one step
        if entry is None:
            return None
        user_id, expires = entry
        return user_id if self._clock() < expires else None


class InMemoryBotLinkStore:
    """Bot links with expiry, for tests. `clock` returns seconds (tests pass a fake clock)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._links: dict[str, tuple[uuid.UUID, float]] = {}

    def put(self, key: str, user_id: uuid.UUID, ttl_seconds: int) -> None:
        self._links[key] = (user_id, self._clock() + ttl_seconds)

    def get(self, key: str) -> uuid.UUID | None:
        entry = self._links.get(key)
        if entry is None:
            return None
        user_id, expires = entry
        return user_id if self._clock() < expires else None

    def delete(self, key: str) -> None:
        self._links.pop(key, None)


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
