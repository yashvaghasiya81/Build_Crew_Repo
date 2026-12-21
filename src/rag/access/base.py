"""Interfaces (Protocols) and value types for login and per-request identity."""

import uuid
from dataclasses import dataclass
from typing import Protocol

from rag.shared import CUBEGLE_TENANT_ID


class AuthError(Exception):
    """Any authentication failure. Callers must not reveal which check failed."""


@dataclass(frozen=True)
class UserRecord:
    """A row of the `users` table, as the store returns it."""

    id: uuid.UUID
    email: str
    password_hash: str
    acl_version: int = 0
    # Spec 015: the user's tenant and whether that tenant is active, from the same DB row.
    tenant_id: uuid.UUID = CUBEGLE_TENANT_ID
    tenant_active: bool = True


@dataclass(frozen=True)
class User:
    """The authenticated caller for one request. Groups were just loaded from the store."""

    id: uuid.UUID
    email: str
    groups: frozenset[uuid.UUID]
    acl_version: int
    # Spec 015: loaded from the user's DB row on every request, never from a token claim.
    tenant_id: uuid.UUID = CUBEGLE_TENANT_ID


@dataclass(frozen=True)
class IssuedToken:
    access_token: str
    expires_in: int  # seconds


@dataclass(frozen=True)
class TelegramGrant:
    """What a redeemed link code gives the bot (spec 006 FR-005, FR-019): a normal access token
    and a link token that renews it until the link ends."""

    access_token: str
    expires_in: int  # seconds
    link_token: str
    link_expires_in: int  # seconds, counted from the redeem


@dataclass(frozen=True)
class VerifiedToken:
    """What a valid token proves: who (`sub`) and which token (`jti`), nothing more."""

    user_id: uuid.UUID
    jti: str
    expires_at: int  # unix seconds


class UserGroupStore(Protocol):
    """Read-only access to users, groups and memberships (the day-1 table contract)."""

    def get_user(self, user_id: uuid.UUID) -> UserRecord | None: ...

    def get_user_by_email(
        self, email: str, tenant_id: uuid.UUID = CUBEGLE_TENANT_ID
    ) -> UserRecord | None: ...

    def tenant_id_for_slug(self, slug: str) -> uuid.UUID | None:
        """The id of the tenant with this slug, or None (spec 015)."""
        ...

    def get_groups(self, user_id: uuid.UUID) -> frozenset[uuid.UUID]: ...


class RevocationStore(Protocol):
    """Remembers revoked token ids (`jti`) until the token would have expired anyway."""

    def revoke(self, jti: str, ttl_seconds: int) -> None: ...

    def is_revoked(self, jti: str) -> bool: ...


class AuthProvider(Protocol):
    """Issues and checks access tokens. `LocalJWTProvider` today; an external IdP later."""

    def issue(self, user_id: uuid.UUID) -> IssuedToken: ...

    def verify(self, token: str) -> VerifiedToken: ...

    def revoke(self, token: str) -> None: ...


class LinkCodeStore(Protocol):
    """One-time link codes for the Telegram channel (spec 006). Keys are keyed hashes of
    the codes, never the codes themselves."""

    def put(self, key: str, user_id: uuid.UUID, ttl_seconds: int) -> None: ...

    def take(self, key: str) -> uuid.UUID | None:
        """Return the user id and delete the code in one atomic step; None if missing or expired."""
        ...


class BotLinkStore(Protocol):
    """Live Telegram links (spec 006 FR-019). Keys are keyed hashes of link tokens. The expiry is
    set once in `put` and never extended."""

    def put(self, key: str, user_id: uuid.UUID, ttl_seconds: int) -> None: ...

    def get(self, key: str) -> uuid.UUID | None:
        """The user id, or None if missing, expired or deleted."""
        ...

    def delete(self, key: str) -> None: ...
