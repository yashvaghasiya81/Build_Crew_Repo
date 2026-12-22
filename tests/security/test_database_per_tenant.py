"""Spec 020: each tenant in its own database, reached with its own login.

Two throwaway tenants get their own databases (`scripts/tenant_db.py create`, i.e.
`rag.shared.db.provision.create`) next to the test directory database `rag_test`; a user of
each is put in their tenant database and the directory. Then:

- every query of a user runs on their own tenant database, as that tenant's login, and a user of
  one tenant is never found in the other's (invariant 1: the tenant comes from the directory,
  not from the request; invariant 6: an unknown user finds nothing, the same as no access);
- a tenant's login cannot connect to any database but its own: not the other tenant's, not the
  directory, not the server's default database (invariant 3, below RLS).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from rag.access.sql_store import SqlUserGroupStore
from rag.shared import TenantDatabases, user_session
from rag.shared.db import load_passwords, normalize_url, tenant_connector
from rag.shared.db.provision import create, database_name

pytestmark = pytest.mark.usefixtures("owner_engine")


@dataclass(frozen=True)
class Pair:
    databases: TenantDatabases
    slugs: tuple[str, str]
    users: tuple[uuid.UUID, uuid.UUID]
    tenants: tuple[uuid.UUID, uuid.UUID]
    secrets: Path
    owner_url: str


@pytest.fixture(scope="module")
def pair(owner_engine: Engine, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Pair]:
    owner_url = make_url(normalize_url(os.environ["TEST_ADMIN_DATABASE_URL"])).set(
        database=owner_engine.url.database
    )
    owner = owner_url.render_as_string(hide_password=False)
    secrets = tmp_path_factory.mktemp("secrets")
    slugs = (f"iso{uuid.uuid4().hex[:8]}", f"iso{uuid.uuid4().hex[:8]}")
    tenants = (uuid.uuid4(), uuid.uuid4())
    users = (uuid.uuid4(), uuid.uuid4())
    with owner_engine.begin() as conn:
        for slug, tid in zip(slugs, tenants, strict=True):
            conn.execute(
                text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :slug)"),
                {"id": tid, "slug": slug},
            )
    try:
        # The first tenant's login exists from before, the old way (inheriting rag_app's rights,
        # CONNECT included): `create` must take that away too.
        with owner_engine.begin() as conn:
            conn.execute(text(f"CREATE ROLE rag_app_{slugs[0]} LOGIN INHERIT IN ROLE rag_app"))
        for slug in slugs:
            create(owner, slug, secrets_dir=secrets)
        for slug, tid, uid in zip(slugs, tenants, users, strict=True):
            tenant_db = create_engine(owner_url.set(database=database_name(slug)))
            with tenant_db.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO users (id, email, password_hash, tenant_id) "
                        "VALUES (:id, :email, 'x', :tid)"
                    ),
                    {"id": uid, "email": f"user@{slug}.example", "tid": tid},
                )
            tenant_db.dispose()
        with owner_engine.begin() as conn:
            for slug, tid, uid in zip(slugs, tenants, users, strict=True):
                conn.execute(
                    text("INSERT INTO user_directory (user_id, tenant_id) VALUES (:u, :t)"),
                    {"u": uid, "t": tid},
                )
                conn.execute(
                    text("UPDATE tenants SET database_name = :d WHERE id = :t"),
                    {"d": database_name(slug), "t": tid},
                )
        connect = tenant_connector(
            owner_url.render_as_string(hide_password=False), secrets / "tenant_app.json", "rag_app"
        )
        databases = TenantDatabases(owner_engine, connect)
        yield Pair(databases, slugs, users, tenants, secrets, owner)
        for engine in databases.all_engines()[1:]:
            engine.dispose()
    finally:
        admin = create_engine(owner_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
        with admin.connect() as conn:
            for slug in slugs:
                conn.execute(text(f"DROP DATABASE IF EXISTS {database_name(slug)} WITH (FORCE)"))
                for prefix in ("rag_app", "rag_ingest"):
                    conn.execute(text(f"DROP ROLE IF EXISTS {prefix}_{slug}"))
        admin.dispose()
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM tenants WHERE id = ANY(:ids)"), {"ids": list(tenants)})


@pytest.mark.spec("020", "FR-002")
def test_each_user_is_served_from_their_own_database(pair: Pair) -> None:
    store = SqlUserGroupStore(pair.databases)
    for slug, uid, other in zip(pair.slugs, pair.users, reversed(pair.users), strict=True):
        with user_session(pair.databases, uid) as session:
            database, login = session.execute(text("SELECT current_database(), session_user")).one()
            assert (database, login) == (database_name(slug), f"rag_app_{slug}")
            # The SQL route and the admin panel still switch to their roles from this login.
            for role in ("rag_reader", "rag_admin"):
                session.execute(text(f"SET LOCAL ROLE {role}"))
                assert session.execute(text("SELECT current_user")).scalar_one() == role
            session.execute(text("SET LOCAL ROLE rag_app"))
            # The other tenant's user does not exist here at all.
            assert (
                session.execute(
                    text("SELECT count(*) FROM users WHERE id = :id"), {"id": other}
                ).scalar_one()
                == 0
            )
        found = store.get_user(uid)
        assert found is not None and found.email == f"user@{slug}.example"
        assert found.tenant_active
    # Each tenant's lookup by email stays in its own database.
    assert store.get_user_by_email(f"user@{pair.slugs[0]}.example", pair.tenants[1]) is None
    # A user missing from the directory is looked up in the directory, which holds none of them:
    # refused exactly like an unknown id (no hint which tenant, if any, they belong to).
    assert store.get_user(uuid.uuid4()) is None


@pytest.mark.spec("020", "FR-003")
def test_tenant_login_cannot_open_another_tenants_database(pair: Pair) -> None:
    url = make_url(normalize_url(pair.owner_url))
    for file, prefix in (("tenant_app.json", "rag_app"), ("tenant_ingest.json", "rag_ingest")):
        passwords = load_passwords(pair.secrets / file)
        for slug, target in zip(pair.slugs, reversed(pair.slugs), strict=True):
            login = url.set(
                drivername="postgresql",
                username=f"{prefix}_{slug}",
                password=passwords[slug],
                database=database_name(slug),
            )
            with psycopg.connect(login.render_as_string(hide_password=False)) as conn:
                # Its own database: allowed, and the session works as the shared role.
                assert conn.execute("SELECT current_user").fetchone() == (prefix,)
            # Another tenant's database, the directory and the server's default database: refused.
            for other in (database_name(target), url.database, "postgres"):
                with pytest.raises(psycopg.OperationalError, match="CONNECT privilege"):
                    psycopg.connect(
                        login.set(database=other).render_as_string(hide_password=False)
                    ).close()


@pytest.mark.spec("020", "FR-004")
def test_rag_app_updates_only_its_own_tenants_widget(owner_engine: Engine, pair: Pair) -> None:
    """Widget settings live in the directory; `rag_app` changes only the row of the tenant in
    `app.tenant_id` (the admin's own, set by the API from their DB row), and none when unset."""
    own, other = pair.tenants
    for tenant_setting, expected in ((str(own), 0), ("", 0)):
        with owner_engine.begin() as conn:
            conn.execute(text("SET LOCAL ROLE rag_app"))
            conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_setting}
            )
            changed = conn.execute(
                text("UPDATE tenants SET widget_title = 'taken over' WHERE id = :id"),
                {"id": other},
            ).rowcount
            assert changed == expected
    with owner_engine.begin() as conn:
        conn.execute(text("SET LOCAL ROLE rag_app"))
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(own)})
        assert (
            conn.execute(
                text("UPDATE tenants SET widget_title = 'ours' WHERE id = :id"), {"id": own}
            ).rowcount
            == 1
        )
        # Never any other column, even on its own row.
        with pytest.raises(Exception, match="permission denied"):
            conn.execute(
                text("UPDATE tenants SET database_name = NULL WHERE id = :id"), {"id": own}
            )
