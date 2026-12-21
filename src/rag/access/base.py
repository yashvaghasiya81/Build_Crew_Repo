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
    password_hash: str | None
    acl_version: int = 0
    # Spec 015: the user's tenant and whether that tenant is active, from the same DB row.
    tenant_id: uuid.UUID = CUBEGLE_TENANT_ID
    tenant_active: bool = True
    # Spec 017: from the same row, on every request (never from a token claim).
    role: str = "member"
    disabled: bool = False

    @property
    def usable(self) -> bool:
        """May this user sign in or call anything: tenant active and user not disabled."""
        return self.tenant_active and not self.disabled


@dataclass(frozen=True)
class TenantInfo:
    """A row of `tenants` (spec 015): who the customer is, how they sign in, their widget."""

    id: uuid.UUID
    slug: str
    name: str
    status: str
    oidc_issuer: str | None = None
    widget_key: str = ""
    allowed_origins: tuple[str, ...] = ()
    widget_title: str = "Assistant"
    widget_color: str = "#4f46e5"

    @property
    def active(self) -> bool:
        return self.status == "active"


@dataclass(frozen=True)
class OidcIdentity:
    """What a verified ID token proves (spec 016): the subject at the issuer and its email.
    Nothing else from the token (groups, roles, tenant) is ever kept."""

    subject: str
    email: str | None
    email_verified: bool


@dataclass(frozen=True)
class User:
    """The authenticated caller for one request. Groups were just loaded from the store."""

    id: uuid.UUID
    email: str
    groups: frozenset[uuid.UUID]
    acl_version: int
    # Spec 015: loaded from the user's DB row on every request, never from a token claim.
    tenant_id: uuid.UUID = CUBEGLE_TENANT_ID
    # Spec 017: admin | member, loaded the same way.
    role: str = "member"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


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

    def get_tenant_by_widget_key(self, key: str) -> TenantInfo | None:
        """The tenant whose widget has this key (spec 018), or None."""
        ...

    def allowed_origins(self) -> frozenset[str]:
        """Every website any active tenant allowed to embed the widget (spec 017 FR-011)."""
        ...

    def get_tenant(self, slug: str) -> TenantInfo | None: ...

    def get_user_by_subject(self, tenant_id: uuid.UUID, subject: str) -> UserRecord | None: ...

    def link_subject(self, user_id: uuid.UUID, subject: str) -> bool:
        """Store the SSO subject for a user that has none yet (spec 016 FR-005). False if the
        user already has a subject (or is gone): nothing is overwritten."""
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
