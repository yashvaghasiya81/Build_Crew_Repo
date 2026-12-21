"""Give a tenant its own database, and move its rows there (spec 020). Owner-only operations.

Run as the database owner (the migrations' role), from `scripts/tenant_db.py`:

- `create`: database `rag_<slug>` (CONNECT revoked from PUBLIC), every migration, the logins
  `rag_app_<slug>` / `rag_ingest_<slug>` with CONNECT on that database only, and their generated
  passwords written to git-ignored JSON files (kept when already there). The logins are NOINHERIT
  members of `rag_app` / `rag_ingest` and every session switches to that role at login
  (`ALTER ROLE ... SET role`), so the grants and row policies of those roles apply unchanged once
  connected, but no CONNECT right is inherited: a tenant login opens its own database and no
  other, not the directory either. `create` also takes CONNECT away from PUBLIC on every other
  database of the server (owners keep it; the directory grants it to `rag_app` / `rag_ingest`). The database's `tenants` table keeps
  only this tenant's row, copied from the directory.
- `move`: copies every row of the tenant from the directory into its database, unchanged
  (COPY, triggers off during the copy), fixes the id sequences, fills `user_directory` and sets
  `tenants.database_name`; from then on the API and ingestion use the tenant database.
- `counts`: rows of the tenant per table, in the directory and in its database.
- `purge`: deletes the tenant's rows from the directory, only when its database holds at least
  as many rows in every table.

Passwords are never printed or logged.
"""

from __future__ import annotations

import io
import json
import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import URL, make_url

from rag.shared.db import load_passwords, login_name, normalize_url
from rag.shared.settings import REPO_ROOT
from rag.shared.tenancy import is_valid_slug

SCHEMA = "rag"
# Every table holding tenant rows (all have tenant_id). `tenants` itself stays in the directory.
TENANT_TABLES = (
    "users",
    "groups",
    "user_groups",
    "documents",
    "chunks",
    "table_sources",
    "table_catalog",
    "leave_records",
    "document_uploads",
    "chat_conversations",
    "chat_messages",
    "audit_log",
)
ROLE_PREFIXES = {"rag_app": "tenant_app.json", "rag_ingest": "tenant_ingest.json"}
SECRETS_DIR = REPO_ROOT / "secrets"


class ProvisionError(Exception):
    """A precondition failed; nothing further was changed."""


def database_name(slug: str) -> str:
    if not is_valid_slug(slug):
        raise ProvisionError(f"not a valid tenant slug: {slug!r}")
    return f"rag_{slug.replace('-', '_')}"


def _psycopg_url(url: URL) -> str:
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


@contextmanager
def _connect(url: URL, *, autocommit: bool = False) -> Iterator[psycopg.Connection]:
    with psycopg.connect(_psycopg_url(url), autocommit=autocommit) as conn:
        yield conn


def _tenant(owner: URL, slug: str) -> tuple[uuid.UUID, str | None]:
    with _connect(owner) as conn:
        row = conn.execute(
            "SELECT id, database_name FROM rag.tenants WHERE slug = %s", (slug,)
        ).fetchone()
    if row is None:
        raise ProvisionError(f"no tenant {slug!r} in the directory")
    return row[0], row[1]


def _write_password(directory: Path, file: str, slug: str, password: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / file
    data: dict[str, str] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    data[slug] = password
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def lock_databases(owner: URL) -> None:
    """Only owners may connect to any database by default (spec 020 FR-003); the directory also
    lets in the shared `rag_app` / `rag_ingest` logins. Tenant databases grant their own logins."""
    directory = owner.database
    if not directory:
        raise ProvisionError("the owner URL must name the directory database")
    with _connect(owner, autocommit=True) as conn:
        names = [
            r[0]
            for r in conn.execute(
                "SELECT datname FROM pg_database WHERE NOT datistemplate"
            ).fetchall()
        ]
        for name in names:
            conn.execute(
                sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name))
            )
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO rag_app, rag_ingest").format(
                sql.Identifier(directory)
            )
        )


def create(owner_url: str, slug: str, secrets_dir: Path = SECRETS_DIR) -> str:
    """Create (or bring up to date) the tenant's database and logins. Returns its name."""
    owner = make_url(normalize_url(owner_url))
    database = database_name(slug)
    tenant_id, _ = _tenant(owner, slug)
    with _connect(owner, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (database,)
        ).fetchone()
        if exists is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        conn.execute(
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database))
        )

    target = owner.set(database=database)
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option(
        "sqlalchemy.url", target.render_as_string(hide_password=False).replace("%", "%%")
    )
    command.upgrade(cfg, "head")

    with _connect(owner, autocommit=True) as conn:
        for prefix, file in ROLE_PREFIXES.items():
            role = login_name(prefix, slug)
            password = load_passwords(secrets_dir / file).get(slug)
            found = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            if found is None:
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(role)))
            if found is None or not password:
                password = secrets.token_urlsafe(32)
                conn.execute(
                    sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
                _write_password(secrets_dir, file, slug, password)
            # No inherited rights (so no inherited CONNECT); the session becomes `prefix` at login.
            conn.execute(sql.SQL("ALTER ROLE {} LOGIN NOINHERIT").format(sql.Identifier(role)))
            conn.execute(
                # Explicit: on Postgres 16 the inherit option belongs to each membership grant, and
                # an existing grant keeps its own (ALTER ROLE NOINHERIT does not change it).
                sql.SQL("GRANT {} TO {} WITH INHERIT FALSE, SET TRUE").format(
                    sql.Identifier(prefix), sql.Identifier(role)
                )
            )
            conn.execute(
                sql.SQL("ALTER ROLE {} SET role = {}").format(
                    sql.Identifier(role), sql.Literal(prefix)
                )
            )
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database), sql.Identifier(role)
                )
            )
    lock_databases(owner)

    # The tenant database knows only its own tenant (copied from the directory).
    with _connect(owner) as src, _connect(target) as dst:
        row = src.execute(
            "SELECT id, slug, name, oidc_issuer, widget_key, allowed_origins, widget_title, "
            "widget_color, status FROM rag.tenants WHERE id = %s",
            (tenant_id,),
        ).fetchone()
        assert row is not None
        dst.execute("SET session_replication_role = replica")
        dst.execute("DELETE FROM rag.tenants WHERE id <> %s", (tenant_id,))
        dst.execute(
            "INSERT INTO rag.tenants (id, slug, name, oidc_issuer, widget_key, allowed_origins, "
            "widget_title, widget_color, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (id) DO UPDATE SET slug = EXCLUDED.slug, name = EXCLUDED.name, "
            "oidc_issuer = EXCLUDED.oidc_issuer, widget_key = EXCLUDED.widget_key, "
            "allowed_origins = EXCLUDED.allowed_origins, widget_title = EXCLUDED.widget_title, "
            "widget_color = EXCLUDED.widget_color, status = EXCLUDED.status",
            row,
        )
    return database


def _columns(conn: psycopg.Connection, table: str) -> list[str]:
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = %s "
        "AND table_name = %s AND is_generated = 'NEVER' ORDER BY ordinal_position",
        (SCHEMA, table),
    ).fetchall()
    return [r[0] for r in rows]


def _count(conn: psycopg.Connection, table: str, tenant_id: uuid.UUID) -> int:
    row = conn.execute(
        sql.SQL("SELECT count(*) FROM {}.{} WHERE tenant_id = %s").format(
            sql.Identifier(SCHEMA), sql.Identifier(table)
        ),
        (tenant_id,),
    ).fetchone()
    return int(row[0]) if row else 0


def counts(owner_url: str, slug: str) -> dict[str, tuple[int, int]]:
    """table -> (rows in the directory, rows in the tenant database)."""
    owner = make_url(normalize_url(owner_url))
    tenant_id, _ = _tenant(owner, slug)
    target = owner.set(database=database_name(slug))
    with _connect(owner) as src, _connect(target) as dst:
        return {t: (_count(src, t, tenant_id), _count(dst, t, tenant_id)) for t in TENANT_TABLES}


def move(owner_url: str, slug: str) -> dict[str, int]:
    """Copy every row of the tenant into its database and switch it over. Returns rows copied."""
    owner = make_url(normalize_url(owner_url))
    tenant_id, current = _tenant(owner, slug)
    database = database_name(slug)
    if current is not None:
        raise ProvisionError(f"tenant {slug!r} already uses {current}")
    target = owner.set(database=database)
    copied: dict[str, int] = {}
    with _connect(owner) as src, _connect(target) as dst:
        for table in TENANT_TABLES:
            if _count(dst, table, tenant_id):
                raise ProvisionError(f"{database}.{table} already has rows of {slug!r}")
        dst.execute("SET session_replication_role = replica")  # no triggers or FK checks
        for table in TENANT_TABLES:
            cols = sql.SQL(", ").join(sql.Identifier(c) for c in _columns(src, table))
            name = sql.SQL("{}.{}").format(sql.Identifier(SCHEMA), sql.Identifier(table))
            buffer = io.BytesIO()
            with src.cursor().copy(
                sql.SQL("COPY (SELECT {} FROM {} WHERE tenant_id = {}) TO STDOUT").format(
                    cols, name, sql.Literal(str(tenant_id))
                )
            ) as out:
                for block in out:
                    buffer.write(bytes(block))
            with dst.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN").format(name, cols)) as inp:
                inp.write(buffer.getvalue())
            copied[table] = _count(dst, table, tenant_id)
            # Sequences (serial / identity) continue after the copied ids.
            for (col,) in dst.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = %s "
                "AND table_name = %s AND (is_identity = 'YES' OR column_default LIKE 'nextval%%')",
                (SCHEMA, table),
            ).fetchall():
                dst.execute(
                    sql.SQL(
                        "SELECT setval(pg_get_serial_sequence({}, {}), "
                        "coalesce((SELECT max({}) FROM {}), 0) + 1, false)"
                    ).format(
                        sql.Literal(f"{SCHEMA}.{table}"),
                        sql.Literal(col),
                        sql.Identifier(col),
                        name,
                    )
                )
        dst.commit()
        users = dst.execute(
            "SELECT id FROM rag.users WHERE tenant_id = %s", (tenant_id,)
        ).fetchall()
        with src.cursor() as cur:
            cur.executemany(
                "INSERT INTO rag.user_directory (user_id, tenant_id) VALUES (%s, %s) "
                "ON CONFLICT (user_id) DO NOTHING",
                [(u[0], tenant_id) for u in users],
            )
        src.execute(
            "UPDATE rag.tenants SET database_name = %s WHERE id = %s", (database, tenant_id)
        )
        src.commit()
    return copied


def purge(owner_url: str, slug: str) -> dict[str, int]:
    """Delete the tenant's rows from the directory once its database holds all of them."""
    owner = make_url(normalize_url(owner_url))
    tenant_id, current = _tenant(owner, slug)
    if current is None:
        raise ProvisionError(f"tenant {slug!r} has not been moved")
    found = counts(owner_url, slug)
    short = [t for t, (here, there) in found.items() if there < here]
    if short:
        raise ProvisionError(f"{current} has fewer rows than the directory in: {', '.join(short)}")
    deleted: dict[str, int] = {}
    with _connect(owner) as src:
        src.execute("SET session_replication_role = replica")
        for table in reversed(TENANT_TABLES):
            cur = src.execute(
                sql.SQL("DELETE FROM {}.{} WHERE tenant_id = %s").format(
                    sql.Identifier(SCHEMA), sql.Identifier(table)
                ),
                (tenant_id,),
            )
            deleted[table] = cur.rowcount
        src.commit()
    return deleted
