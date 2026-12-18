"""Ingestion (spec 002): the rag_ingest writer role, leave-record notes, table_sources.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-17

Role
- rag_ingest: the sync process's login role. NOSUPERUSER NOBYPASSRLS, so row-level
  security and grants apply to it (the owner role is the cluster superuser and skips
  RLS). It writes documents, chunks, leave_records, table_catalog and table_sources
  through its own `*_ingest_write` policies, reads only id/email/acl_version of users,
  and may update only acl_version. It cannot read password hashes or the audit log.
  Its password comes from RAG_INGEST_PASSWORD and is set only when the role is first
  created; its URL lives only in `.env.ingest` (FR-065, FR-066).

Schema
- leave_records.note (the owner's free-text note; holds their canary in synthetic data)
  and leave_records.source_id (which CSV loaded the row). The existing owner-only RLS
  policy covers both.
- table_sources: which table source files are loaded, with their content hash.
  RLS forced, writable only by rag_ingest, invisible to rag_app and rag_reader.

Existing rag_app / rag_reader grants and SELECT policies are not changed (FR-042).
"""

import os

from alembic import op
from sqlalchemy import text

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "rag_ingest"
PASSWORD_ENV = "RAG_INGEST_PASSWORD"
WRITE_TABLES = ("documents", "chunks", "leave_records", "table_sources")


def _create_role() -> None:
    bind = op.get_bind()
    exists = bind.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ROLE}).scalar()
    if not exists:
        password = os.environ.get(PASSWORD_ENV)
        if password:
            # format(%L) quotes the password safely; DDL takes no bind parameters.
            stmt = bind.execute(
                text("SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :r, :p)"),
                {"r": ROLE, "p": password},
            ).scalar_one()
        else:
            stmt = f"CREATE ROLE {ROLE} LOGIN"
        op.execute(stmt)
    op.execute(f"ALTER ROLE {ROLE} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT")


def upgrade() -> None:
    _create_role()

    op.execute("""
        ALTER TABLE leave_records
            ADD COLUMN note text NOT NULL DEFAULT '',
            ADD COLUMN source_id text;
        CREATE INDEX leave_records_source_idx ON leave_records (source_id);

        CREATE TABLE table_sources (
            source_id    text PRIMARY KEY,
            table_name   text NOT NULL,
            content_hash text NOT NULL,
            loaded_at    timestamptz NOT NULL DEFAULT now()
        );
        ALTER TABLE table_sources ENABLE ROW LEVEL SECURITY;
        ALTER TABLE table_sources FORCE ROW LEVEL SECURITY;
        -- 0001's REVOKE ALL only covered tables that existed then.
        REVOKE ALL ON table_sources FROM PUBLIC, rag_app, rag_reader;
    """)

    for table in WRITE_TABLES:
        op.execute(
            f"CREATE POLICY {table}_ingest_write ON {table} FOR ALL TO {ROLE} "
            "USING (true) WITH CHECK (true)"
        )

    op.execute(f"""
        GRANT USAGE ON SCHEMA public TO {ROLE};
        GRANT SELECT, INSERT, UPDATE, DELETE
            ON documents, chunks, leave_records, table_sources, table_catalog TO {ROLE};
        GRANT SELECT (id, email, acl_version) ON users TO {ROLE};
        GRANT UPDATE (acl_version) ON users TO {ROLE};
        GRANT SELECT ON groups, user_groups TO {ROLE};
        -- The existing SELECT policies have no TO clause, so Postgres evaluates them for
        -- rag_ingest too. With app.user_id unset both functions return nothing.
        GRANT EXECUTE ON FUNCTION app_current_user(), app_current_groups() TO {ROLE};
    """)


def downgrade() -> None:
    # The role is cluster-wide and may be used by other databases, so it is kept; its
    # privileges in this database are removed.
    op.execute(f"""
        REVOKE ALL ON documents, chunks, leave_records, table_catalog FROM {ROLE};
        REVOKE ALL ON users, groups, user_groups FROM {ROLE};
        REVOKE EXECUTE ON FUNCTION app_current_user(), app_current_groups() FROM {ROLE};
        REVOKE USAGE ON SCHEMA public FROM {ROLE};
        DROP POLICY IF EXISTS documents_ingest_write ON documents;
        DROP POLICY IF EXISTS chunks_ingest_write ON chunks;
        DROP POLICY IF EXISTS leave_records_ingest_write ON leave_records;
        DROP TABLE IF EXISTS table_sources;
        DROP INDEX IF EXISTS leave_records_source_idx;
        ALTER TABLE leave_records DROP COLUMN IF EXISTS source_id, DROP COLUMN IF EXISTS note;
    """)
