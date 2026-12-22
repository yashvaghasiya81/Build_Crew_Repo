"""The admin module's one entry point (spec 017): input rules, then the store.

Validation happens here, before any database work, so bad input changes nothing. Tenant
scoping is the store's job (database role + app filter)."""

from __future__ import annotations

import re
import uuid
from ipaddress import AddressValueError, IPv4Address, IPv4Network
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from rag.admin.base import (
    Actor,
    AdminDocument,
    AdminGroup,
    AdminStore,
    AdminUser,
    Dashboard,
    Invalid,
    Role,
    Upload,
    UsageDay,
    WidgetSettings,
)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
UPLOAD_TYPES = (".md", ".txt", ".pdf", ".docx", ".png", ".jpg", ".jpeg")
MAX_ORIGINS = 20
_EMAIL = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,120}$")
_DEV_HOSTS = ("localhost", "127.0.0.1")
# Home and office networks (RFC 1918): never reachable from the internet.
_PRIVATE_NETWORKS = tuple(IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def _is_local_host(host: str) -> bool:
    """This machine or an address on the local network, written as a plain IPv4 address."""
    if host in _DEV_HOSTS:
        return True
    try:
        address = IPv4Address(host)
    except AddressValueError:
        return False
    return any(address in network for network in _PRIVATE_NETWORKS)


def normalize_origin(value: str) -> str:
    """`https://host[:port]`, or `http://` for localhost and local network addresses (testing)."""
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        raise Invalid(f"Not a website address: {value[:80]}") from None
    host = (parts.hostname or "").lower()
    ok_scheme = parts.scheme == "https" or (parts.scheme == "http" and _is_local_host(host))
    if (
        not ok_scheme
        or not host
        or parts.username
        or parts.password
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or "*" in value
    ):
        raise Invalid(
            "Use https://your-site.com (http:// works only for testing, with localhost or a local "
            f"address like 192.168.1.12): {value[:80]}"
        )
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def safe_filename(name: str) -> str:
    base = PurePosixPath(name.replace("\\", "/")).name.strip()
    if not base.lower().endswith(UPLOAD_TYPES):
        raise Invalid("Upload a .md, .txt, .pdf, .docx, .png or .jpg file.")
    stem, dot, ext = base.rpartition(".")
    cleaned = re.sub(r"[^A-Za-z0-9 ._-]", "-", stem).strip(" .-")[:100]
    full = f"{cleaned}{dot}{ext.lower()}"
    if not cleaned or not _FILENAME.match(full):
        raise Invalid("Rename the file using letters, numbers, spaces, dots or dashes.")
    return full


class AdminService:
    def __init__(self, store: AdminStore) -> None:
        self._store = store

    # users
    def list_users(self, actor: Actor) -> list[AdminUser]:
        return self._store.list_users(actor)

    def add_user(self, actor: Actor, email: str, role: Role = "member") -> AdminUser:
        email = email.strip().lower()
        if not _EMAIL.match(email) or len(email) > 254:
            raise Invalid("Enter a valid email address.")
        return self._store.add_user(actor, email, role)

    def update_user(
        self, actor: Actor, user_id: uuid.UUID, role: Role | None, disabled: bool | None
    ) -> AdminUser:
        return self._store.update_user(actor, user_id, role, disabled)

    # groups
    def list_groups(self, actor: Actor) -> list[AdminGroup]:
        return self._store.list_groups(actor)

    def create_group(self, actor: Actor, name: str) -> AdminGroup:
        name = " ".join(name.split())
        if not 1 <= len(name) <= 80:
            raise Invalid("A group name has 1 to 80 characters.")
        return self._store.create_group(actor, name)

    def delete_group(self, actor: Actor, group_id: uuid.UUID) -> None:
        self._store.delete_group(actor, group_id)

    def set_member(
        self, actor: Actor, group_id: uuid.UUID, user_id: uuid.UUID, member: bool
    ) -> None:
        self._store.set_member(actor, group_id, user_id, member)

    # documents
    def list_documents(self, actor: Actor) -> list[AdminDocument]:
        return self._store.list_documents(actor)

    def upload(
        self,
        actor: Actor,
        filename: str,
        content: bytes,
        user_ids: tuple[uuid.UUID, ...],
        group_ids: tuple[uuid.UUID, ...],
    ) -> uuid.UUID:
        name = safe_filename(filename)
        if not content:
            raise Invalid("The file is empty.")
        if len(content) > MAX_UPLOAD_BYTES:
            raise Invalid("The file is larger than 10 MB.")
        if not user_ids and not group_ids:
            raise Invalid("Choose at least one user or group who may read it.")
        return self._store.upload(actor, Upload(name, content, user_ids, group_ids))

    def delete_document(self, actor: Actor, item_id: uuid.UUID) -> None:
        self._store.delete_document(actor, item_id)

    # widget, usage
    def get_widget(self, actor: Actor) -> WidgetSettings:
        return self._store.get_widget(actor)

    def update_widget(
        self, actor: Actor, origins: list[str], title: str, color: str
    ) -> WidgetSettings:
        if len(origins) > MAX_ORIGINS:
            raise Invalid(f"At most {MAX_ORIGINS} websites.")
        normal = tuple(dict.fromkeys(normalize_origin(o) for o in origins if o.strip()))
        title = " ".join(title.split())
        if not 1 <= len(title) <= 60:
            raise Invalid("The title has 1 to 60 characters.")
        if not _COLOR.match(color):
            raise Invalid("The colour is a hex value like #4f46e5.")
        return self._store.update_widget(actor, normal, title, color.lower())

    def usage(self, actor: Actor, days: int = 30) -> list[UsageDay]:
        if not 1 <= days <= 90:
            raise Invalid("Days must be between 1 and 90.")
        return self._store.usage(actor, days)

    def dashboard(self, actor: Actor, days: int = 30) -> Dashboard:
        """Spec 023: the admin's own company only."""
        if not 1 <= days <= 90:
            raise Invalid("Days must be between 1 and 90.")
        return self._store.dashboard(actor, days)
