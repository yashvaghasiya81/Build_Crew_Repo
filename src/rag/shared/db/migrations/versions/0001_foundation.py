"""Foundation: roles, core tables, and row-level security.

Revision ID: 0001
Revises:
Create Date: 2026-12-17

Roles
- The migration runs as the owner (a superuser in dev). It owns every table.
- rag_app: the API's login role. Reads users/groups/documents/chunks, writes audit_log.
  NOSUPERUSER NOBYPASSRLS, so row-level security always applies to it.
- rag_reader: the SQL route's role (the app switches to it with SET LOCAL ROLE).
  Reads only data tables such as leave_records, never users or chunks.
Passwords come from RAG_APP_PASSWORD / RAG_READER_PASSWORD and are set only when a
role is first created; an existing role keeps its password.

Row-level security reads the per-transaction setting app.user_id. If it is not set,
the user is NULL and every policy returns no rows (fail closed). Groups are read from
user_groups on every query, never from token claims.
"""

import os

from alembic import op
from sqlalchemy import text

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

ROLES = {"rag_app": "RAG_APP_PASSWORD", "rag_reader": "RAG_READER_PASSWORD"}
RLS_TABLES = ("documents", "chunks", "leave_records")


def _create_roles() -> None:
    bind = op.get_bind()
    for role, password_env in ROLES.items():
        exists = bind.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar()
        if not exists:
            password = os.environ.get(password_env)
            if password:
                # format(%L) quotes the password safely; DDL takes no bind parameters.
                stmt = bind.execute(
                    text("SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :r, :p)"),
                    {"r": role, "p": password},
                ).scalar_one()
            else:
                stmt = f"CREATE ROLE {role} LOGIN"
            op.execute(stmt)
        op.execute(
            f"ALTER ROLE {role} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT"
        )
    # The app switches to rag_reader for generated SQL (SET LOCAL ROLE rag_reader).
    op.execute("GRANT rag_reader TO rag_app")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    _create_roles()

    op.execute("""
        CREATE TABLE users (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            email         text NOT NULL UNIQUE,
            password_hash text NOT NULL,
            acl_version   integer NOT NULL DEFAULT 0,
            created_at    timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE groups (
            id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL UNIQUE
        );
        CREATE TABLE user_groups (
            user_id  uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            group_id uuid NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
            PRIMARY KEY (user_id, group_id)
        );
        CREATE INDEX user_groups_group_idx ON user_groups (group_id);

        CREATE TABLE documents (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            source         text NOT NULL,
            source_id      text NOT NULL,
            title          text NOT NULL,
            content_hash   text,
            allowed_users  uuid[] NOT NULL DEFAULT '{}',
            allowed_groups uuid[] NOT NULL DEFAULT '{}',
            updated_at     timestamptz NOT NULL DEFAULT now(),
            UNIQUE (source, source_id)
        );

        CREATE TABLE chunks (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id    uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            ordinal        integer NOT NULL,
            text           text NOT NULL,
            embedding      vector(384),
            tsv            tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
            allowed_users  uuid[] NOT NULL DEFAULT '{}',
            allowed_groups uuid[] NOT NULL DEFAULT '{}',
            UNIQUE (document_id, ordinal)
        );
        CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
        CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);
        CREATE INDEX chunks_allowed_users_gin ON chunks USING gin (allowed_users);
        CREATE INDEX chunks_allowed_groups_gin ON chunks USING gin (allowed_groups);

        CREATE TABLE table_catalog (
            table_name   text PRIMARY KEY,
            description  text NOT NULL,
            columns      jsonb NOT NULL,
            owner_column text NOT NULL
        );

        CREATE TABLE leave_records (
            id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            leave_type text NOT NULL,
            start_date date NOT NULL,
            end_date   date NOT NULL,
            days       numeric(4, 1) NOT NULL CHECK (days > 0)
        );
        CREATE INDEX leave_records_user_idx ON leave_records (user_id);

        CREATE TABLE audit_log (
            id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            created_at        timestamptz NOT NULL DEFAULT now(),
            request_id        uuid NOT NULL,
            user_id           uuid,
            route             text NOT NULL,
            chunk_ids         uuid[] NOT NULL DEFAULT '{}',
            document_ids      uuid[] NOT NULL DEFAULT '{}',
            sql_text          text,
            model             text,
            guardrail_actions jsonb NOT NULL DEFAULT '{}',
            latency_ms        integer NOT NULL
        );
        CREATE INDEX audit_log_user_idx ON audit_log (user_id, created_at);
    """)

    op.execute("""
        CREATE FUNCTION app_current_user() RETURNS uuid
        LANGUAGE sql STABLE
        AS $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$;

        -- SECURITY DEFINER: reads user_groups with the owner's rights, so neither
        -- role needs direct access to other users' memberships.
        CREATE FUNCTION app_current_groups() RETURNS uuid[]
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT coalesce(array_agg(group_id), '{}')
            FROM user_groups WHERE user_id = app_current_user()
        $$;

        REVOKE ALL ON FUNCTION app_current_user(), app_current_groups() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION app_current_user(), app_current_groups()
            TO rag_app, rag_reader;
    """)

    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    op.execute("""
        CREATE POLICY documents_acl ON documents FOR SELECT
            USING (app_current_user() = ANY (allowed_users)
                   OR allowed_groups && app_current_groups());
        CREATE POLICY chunks_acl ON chunks FOR SELECT
            USING (app_current_user() = ANY (allowed_users)
                   OR allowed_groups && app_current_groups());
        CREATE POLICY leave_records_owner ON leave_records FOR SELECT
            USING (user_id = app_current_user());
    """)

    # FORCE ROW LEVEL SECURITY also binds the owner. Ingestion (Phase 2) writes as the
    # owner, so give the owner explicit write policies; app roles get none.
    for table in RLS_TABLES:
        op.execute(
            f"CREATE POLICY {table}_owner_write ON {table} FOR ALL TO CURRENT_USER "
            "USING (true) WITH CHECK (true)"
        )

    op.execute("""
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
        GRANT USAGE ON SCHEMA public TO rag_app, rag_reader;
        GRANT SELECT ON users, groups, user_groups, documents, chunks, table_catalog
            TO rag_app;
        GRANT INSERT ON audit_log TO rag_app;
        GRANT SELECT ON leave_records TO rag_reader;
    """)


def downgrade() -> None:
    # Roles are cluster-wide and may be used by other databases, so they are kept.
    op.execute("""
        DROP TABLE IF EXISTS audit_log, leave_records, table_catalog, chunks, documents,
            user_groups, groups, users CASCADE;
        DROP FUNCTION IF EXISTS app_current_groups(), app_current_user();
    """)
