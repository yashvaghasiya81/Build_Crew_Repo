"""Database access: engine creation and per-user transactions.

Every query that touches user data must run inside `user_session`, which sets
`app.user_id` for that transaction only. Row-level security policies read it, so a
missing or wrong user id returns no rows rather than someone else's.
"""

import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from rag.shared.db.tenants import (
    TenantDatabases,
    TenantDatabaseUnavailable,
    as_databases,
    engine_for_user,
    load_passwords,
    login_name,
    tenant_connector,
)

_SCHEMES = ("postgresql://", "postgres://")


def normalize_url(url: str) -> str:
    """Point plain postgres URLs at the psycopg 3 driver this project installs."""
    for scheme in _SCHEMES:
        if url.startswith(scheme):
            return "postgresql+psycopg://" + url[len(scheme) :]
    return url


def make_engine(url: str) -> Engine:
    return create_engine(normalize_url(url), pool_pre_ping=True)


_APP_DATABASES: dict[tuple[str, str], TenantDatabases] = {}
_APP_LOCK = threading.Lock()


def app_databases(database_url: str, passwords_file: Path) -> TenantDatabases:
    """The API's one `TenantDatabases` (spec 020): the directory at `database_url` (rag_app)
    and each tenant database with its own `rag_app_<slug>` login. Without a passwords file,
    every tenant is served by that one database."""
    key = (database_url, str(passwords_file))
    with _APP_LOCK:
        found = _APP_DATABASES.get(key)
        if found is None:
            connect = (
                tenant_connector(
                    normalize_url(database_url), passwords_file, "rag_app", pool_pre_ping=True
                )
                if passwords_file.is_file()
                else None
            )
            found = TenantDatabases(make_engine(database_url), connect)
            _APP_DATABASES[key] = found
        return found


@contextmanager
def user_session(engine: Engine | TenantDatabases, user_id: uuid.UUID) -> Iterator[Session]:
    """One transaction scoped to `user_id`; commits on success, rolls back on error.

    With `TenantDatabases` (spec 020) it runs on that user's tenant database.

    `set_config(..., true)` is the parameterised form of `SET LOCAL`, so the id can
    never be used for SQL injection, and it is cleared when the transaction ends.
    """
    with Session(engine_for_user(engine, user_id)) as session, session.begin():
        session.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)})
        yield session


__all__ = [
    "TenantDatabaseUnavailable",
    "TenantDatabases",
    "app_databases",
    "as_databases",
    "engine_for_user",
    "load_passwords",
    "login_name",
    "make_engine",
    "normalize_url",
    "tenant_connector",
    "user_session",
]
