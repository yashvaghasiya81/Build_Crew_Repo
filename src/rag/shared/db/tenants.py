"""Which database serves a tenant or a user (spec 020).

The directory database (`rag_assistant`) holds `tenants` (with `database_name`) and
`user_directory` (user id -> tenant id). A tenant whose `database_name` is set has every row of
its own in that database, reached with its own login role (`<prefix>_<slug>`, password from a
git-ignored JSON file). A tenant without one is served by the directory database itself (the
shared model: tests, and the state before `scripts/tenant_db.py move`).

A user is routed by the directory row only. A user without one is looked up in the directory
database, which holds no users once tenants are moved: they are refused like an unknown user
(fail closed). Which tenant database answers never depends on anything in the request.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

TENANT_TTL_SECONDS = 60.0

# (slug, database name) -> engine of that tenant database
Connect = Callable[[str, str], Engine]


class TenantDatabaseUnavailable(Exception):
    """A tenant has its own database but no login for it is configured: refuse, never fall back."""


class TenantDatabases:
    def __init__(self, control: Engine, connect: Connect | None = None) -> None:
        self.control = control
        self._connect = connect
        self._lock = threading.Lock()
        self._engines: dict[str, Engine] = {}
        self._tenants: dict[uuid.UUID, tuple[float, str, str | None]] = {}
        self._users: dict[uuid.UUID, uuid.UUID] = {}

    @property
    def separate(self) -> bool:
        """True when tenants may have their own databases (production); False = one database."""
        return self._connect is not None

    # -- lookups in the directory --------------------------------------------------------

    def _tenant(self, tenant_id: uuid.UUID) -> tuple[str, str | None] | None:
        now = time.monotonic()
        cached = self._tenants.get(tenant_id)
        if cached is not None and now - cached[0] < TENANT_TTL_SECONDS:
            return cached[1], cached[2]
        with self.control.connect() as conn:
            row = conn.execute(
                text("SELECT slug, database_name FROM tenants WHERE id = :id"), {"id": tenant_id}
            ).one_or_none()
        if row is None:
            return None
        self._tenants[tenant_id] = (now, str(row.slug), row.database_name)
        return str(row.slug), row.database_name

    def tenant_of(self, user_id: uuid.UUID) -> uuid.UUID | None:
        found = self._users.get(user_id)
        if found is not None:
            return found
        with self.control.connect() as conn:
            tenant = conn.execute(
                text("SELECT tenant_id FROM user_directory WHERE user_id = :id"), {"id": user_id}
            ).scalar_one_or_none()
        if isinstance(tenant, uuid.UUID):
            self._users[user_id] = tenant  # a user never changes tenant
            return tenant
        return None

    # -- engines -------------------------------------------------------------------------

    def for_tenant(self, tenant_id: uuid.UUID) -> Engine:
        if self._connect is None:
            return self.control
        tenant = self._tenant(tenant_id)
        if tenant is None:
            return self.control
        slug, database = tenant
        if database is None:
            return self.control
        with self._lock:
            engine = self._engines.get(database)
            if engine is None:
                engine = self._connect(slug, database)
                self._engines[database] = engine
        return engine

    def for_user(self, user_id: uuid.UUID) -> Engine:
        if self._connect is None:
            return self.control
        tenant = self.tenant_of(user_id)
        return self.control if tenant is None else self.for_tenant(tenant)

    def has_own_database(self, tenant_id: uuid.UUID) -> bool:
        if self._connect is None:
            return False
        tenant = self._tenant(tenant_id)
        return tenant is not None and tenant[1] is not None

    def register_user(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """Record a new user of a tenant with its own database (admin adds a user)."""
        if not self.has_own_database(tenant_id):
            return
        with self.control.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO user_directory (user_id, tenant_id) VALUES (:u, :t) "
                    "ON CONFLICT (user_id) DO NOTHING"
                ),
                {"u": user_id, "t": tenant_id},
            )
        self._users[user_id] = tenant_id

    def all_engines(self) -> list[Engine]:
        """The directory and every tenant database in use (health checks)."""
        if self._connect is None:
            return [self.control]
        with self.control.connect() as conn:
            rows = conn.execute(
                text("SELECT id FROM tenants WHERE status = 'active' AND database_name IS NOT NULL")
            ).scalars()
            ids = list(rows)
        return [self.control, *(self.for_tenant(t) for t in ids)]


def as_databases(engine: Engine | TenantDatabases) -> TenantDatabases:
    """A plain engine is one database for every tenant (tests, single-database setups)."""
    return engine if isinstance(engine, TenantDatabases) else TenantDatabases(engine)


def engine_for_user(engine: Engine | TenantDatabases, user_id: uuid.UUID) -> Engine:
    return engine.for_user(user_id) if isinstance(engine, TenantDatabases) else engine


def login_name(prefix: str, slug: str) -> str:
    """The tenant's own database login, e.g. `rag_app_cubegle` (dashes become underscores)."""
    return f"{prefix}_{slug.replace('-', '_')}"


def load_passwords(path: Path) -> dict[str, str]:
    """`{"<slug>": "<password>"}` from a git-ignored JSON file; empty when it does not exist."""
    if not path.is_file():
        return {}
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in loaded.items()}


def tenant_connector(
    base_url: str, passwords_file: Path, role_prefix: str, **engine_args: object
) -> Connect:
    """Engines for tenant databases: the base URL's host and port, the tenant's own login
    `<role_prefix>_<slug>` and its password from `passwords_file` (read when first needed)."""

    def connect(slug: str, database: str) -> Engine:
        password = load_passwords(passwords_file).get(slug)
        if not password:
            raise TenantDatabaseUnavailable(slug)
        url = make_url(base_url).set(
            username=login_name(role_prefix, slug), password=password, database=database
        )
        return create_engine(url, **engine_args)

    return connect
