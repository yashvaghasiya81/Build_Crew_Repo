"""App schema: move every project table and function out of `public` into schema `rag`.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-18

`ALTER ... SET SCHEMA` keeps rows, indexes, identity sequences, foreign keys, RLS policies
and grants. The database's default `search_path` becomes `rag, public`, so queries keep
using plain table names, and `public` stays reachable for the pgvector `vector` type.
`alembic_version` stays in `public`: it is Alembic's bookkeeping, not project data.
"""

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

SCHEMA = "rag"
TABLES = (
    "users",
    "groups",
    "user_groups",
    "documents",
    "chunks",
    "table_catalog",
    "leave_records",
    "table_sources",
    "audit_log",
)
FUNCTIONS = ("app_current_user()", "app_current_groups()")
ROLES = ("rag_app", "rag_reader", "rag_ingest")


def _grant_usage(action: str) -> None:
    verb = (
        "GRANT USAGE ON SCHEMA {s} TO {r}"
        if action == "grant"
        else ("REVOKE USAGE ON SCHEMA {s} FROM {r}")
    )
    for role in ROLES:
        stmt = verb.format(s=SCHEMA, r=role)
        op.execute(
            f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
            f"THEN EXECUTE '{stmt}'; END IF; END $$"
        )


def _set_db_search_path(path: str) -> None:
    op.execute(
        f"DO $$ BEGIN EXECUTE format('ALTER DATABASE %I SET search_path = {path}', "
        "current_database()); END $$"
    )


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA {SCHEMA} AUTHORIZATION CURRENT_USER")
    op.execute(f"REVOKE ALL ON SCHEMA {SCHEMA} FROM PUBLIC")
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} SET SCHEMA {SCHEMA}")
    for fn in FUNCTIONS:
        op.execute(f"ALTER FUNCTION public.{fn} SET SCHEMA {SCHEMA}")
    # The SECURITY DEFINER function must resolve user_groups in the new schema only.
    op.execute(f"ALTER FUNCTION {SCHEMA}.app_current_groups() SET search_path = {SCHEMA}, pg_temp")
    _grant_usage("grant")
    _set_db_search_path(f"{SCHEMA}, public")
    op.execute(f"SET search_path = {SCHEMA}, public")


def downgrade() -> None:
    _set_db_search_path('"$user", public')
    op.execute("SET search_path = public")
    op.execute(f"ALTER FUNCTION {SCHEMA}.app_current_groups() SET search_path = public, pg_temp")
    for fn in FUNCTIONS:
        op.execute(f"ALTER FUNCTION {SCHEMA}.{fn} SET SCHEMA public")
    for table in TABLES:
        op.execute(f"ALTER TABLE {SCHEMA}.{table} SET SCHEMA public")
    _grant_usage("revoke")
    op.execute(f"DROP SCHEMA {SCHEMA}")
