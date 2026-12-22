"""Admin panel types (spec 017). Every call names the acting admin; the store derives the tenant
from that admin's database row (via `app.user_id`) and filters by it in SQL as well."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal, Protocol

Role = Literal["admin", "member"]


class AdminError(Exception):
    """Base class: mapped to an HTTP status by the API. The message is safe to show."""


class NotFound(AdminError):
    """Unknown id, or an id of another tenant (indistinguishable on purpose, invariant 6)."""


class Conflict(AdminError):
    """The change would break a rule (duplicate, last admin, synced document)."""


class Invalid(AdminError):
    """Bad input; nothing was changed."""


@dataclass(frozen=True)
class Actor:
    """The admin making the call: id and tenant come from the DB row loaded for this request."""

    id: uuid.UUID
    tenant_id: uuid.UUID


@dataclass(frozen=True)
class AdminUser:
    id: uuid.UUID
    email: str
    role: str
    disabled: bool
    groups: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True)
class AdminGroup:
    id: uuid.UUID
    name: str
    members: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True)
class AdminDocument:
    id: uuid.UUID
    kind: Literal["document", "upload"]
    title: str
    source: str
    status: Literal["ingested", "pending", "processing", "failed"]
    users: tuple[uuid.UUID, ...] = ()
    groups: tuple[uuid.UUID, ...] = ()
    reason: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class WidgetSettings:
    tenant: str
    widget_key: str
    allowed_origins: tuple[str, ...]
    title: str
    color: str


@dataclass(frozen=True)
class UsageDay:
    day: date
    questions: int
    answered: int
    no_answer: int
    refused: int


@dataclass(frozen=True)
class DashboardDay:
    day: date
    questions: int
    people: int
    answered: int
    no_answer: int
    refused: int
    failed: int
    typical_ms: int | None


@dataclass(frozen=True)
class Dashboard:
    """One company's usage and speed (spec 023): counts and times only, never who or what."""

    questions: int
    people: int
    answered: int
    no_answer: int
    refused: int
    failed: int
    cached: int
    documents: int  # answered from documents
    records: int  # from the person's own records
    both: int
    average_ms: int | None  # None: no answers in the period
    typical_ms: int | None  # half were faster
    slow_ms: int | None  # 95 of 100 were faster
    days: tuple[DashboardDay, ...] = ()


@dataclass(frozen=True)
class Upload:
    filename: str
    content: bytes
    user_ids: tuple[uuid.UUID, ...] = ()
    group_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)


class AdminStore(Protocol):
    def list_users(self, actor: Actor) -> list[AdminUser]: ...
    def add_user(self, actor: Actor, email: str, role: Role) -> AdminUser: ...
    def update_user(
        self, actor: Actor, user_id: uuid.UUID, role: Role | None, disabled: bool | None
    ) -> AdminUser: ...
    def list_groups(self, actor: Actor) -> list[AdminGroup]: ...
    def create_group(self, actor: Actor, name: str) -> AdminGroup: ...
    def delete_group(self, actor: Actor, group_id: uuid.UUID) -> None: ...
    def set_member(
        self, actor: Actor, group_id: uuid.UUID, user_id: uuid.UUID, member: bool
    ) -> None: ...
    def list_documents(self, actor: Actor) -> list[AdminDocument]: ...
    def upload(self, actor: Actor, upload: Upload) -> uuid.UUID: ...
    def delete_document(self, actor: Actor, item_id: uuid.UUID) -> None: ...
    def get_widget(self, actor: Actor) -> WidgetSettings: ...
    def update_widget(
        self, actor: Actor, origins: tuple[str, ...], title: str, color: str
    ) -> WidgetSettings: ...
    def usage(self, actor: Actor, days: int) -> list[UsageDay]: ...
    def dashboard(self, actor: Actor, days: int) -> Dashboard: ...
