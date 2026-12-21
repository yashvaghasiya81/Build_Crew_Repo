"""Multi-tenancy (spec 015): a `tenants` table and `tenant_id` on every data table.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-21

- `tenants`: one row per customer company. Seeded with `cubegle` (fixed id, owns every row
  that existed before this migration) and the synthetic demo tenant `acme`.
- `tenant_id` on users, groups, user_groups, documents, chunks, leave_records, table_catalog,
  table_sources, audit_log, chat_conversations, chat_messages. Existing rows are backfilled to
  Cubegle; new rows default to `app_row_tenant()` (the current user's tenant, else the session's
  `app.tenant_id`, else Cubegle), so existing INSERTs keep working and land in the right tenant.
- Functions (schema rag):
    app_current_tenant()  tenant of `app.user_id`'s users row (SECURITY DEFINER). NULL when no
                          user is set, so the policies below fail closed.
    app_session_tenant()  the `app.tenant_id` setting; used by ingestion (no user) and admin.
    app_row_tenant()      column default described above.
- Policies: the tenant check is added as RESTRICTIVE policies, ANDed with the existing ACL /
  owner policies, which are left exactly as they were:
    rag_app, rag_reader   documents, chunks, leave_records: tenant_id = app_current_tenant()
    rag_app               chat_conversations, chat_messages (read AND write): same
    rag_ingest            documents, chunks, leave_records, table_sources, table_catalog:
                          tenant_id = session tenant (default Cubegle), so a sync can only
                          touch its own tenant's rows
  `table_catalog` gets RLS: rag_app sees its user's tenant only; rag_ingest its session tenant.
- Integrity: composite foreign keys make a membership, chunk, leave row or chat row of one tenant
  pointing at a user, group or document of another tenant impossible.
- Unique keys become per tenant: users (tenant_id, email), groups (tenant_id, name),
  documents (tenant_id, source, source_id), table_catalog PK (tenant_id, table_name),
  table_sources PK (tenant_id, source_id).

Downgrade deletes every non-Cubegle row, then restores the 0008 schema exactly; Cubegle's data
is kept.
"""

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None

CUBEGLE = "00000000-0000-0000-0000-000000000001"
ACME = "00000000-0000-0000-0000-000000000002"

TENANT_TABLES = (
    "users",
    "groups",
    "user_groups",
    "documents",
    "chunks",
    "leave_records",
    "table_catalog",
    "table_sources",
    "audit_log",
    "chat_conversations",
    "chat_messages",
)
# Tables the app roles read under RLS: the tenant check joins their existing policies.
APP_READ_TABLES = ("documents", "chunks", "leave_records")
HISTORY_TABLES = ("chat_conversations", "chat_messages")
INGEST_TABLES = ("documents", "chunks", "leave_records", "table_sources", "table_catalog")
FUNCTIONS = ("app_current_tenant()", "app_session_tenant()", "app_row_tenant()")
ROLES = ("rag_app", "rag_reader", "rag_ingest")

_CURRENT = "(SELECT app_current_tenant())"
_SESSION = f"coalesce((SELECT app_session_tenant()), '{CUBEGLE}'::uuid)"


def _widget_key() -> str:
    # 64 hex characters, random per tenant (not a secret: it identifies the tenant's widget).
    return "encode(sha256(gen_random_uuid()::text::bytea), 'hex')"


def upgrade() -> None:
    op.execute(f"""
        CREATE TABLE tenants (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            slug            text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9-]{{2,40}}$'),
            name            text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
            oidc_issuer     text UNIQUE,
            widget_key      text NOT NULL UNIQUE DEFAULT {_widget_key()},
            allowed_origins text[] NOT NULL DEFAULT '{{}}',
            widget_title    text NOT NULL DEFAULT 'Assistant'
                            CHECK (char_length(widget_title) BETWEEN 1 AND 60),
            widget_color    text NOT NULL DEFAULT '#4f46e5'
                            CHECK (widget_color ~ '^#[0-9a-fA-F]{{6}}$'),
            status          text NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'suspended')),
            created_at      timestamptz NOT NULL DEFAULT now()
        );
        INSERT INTO tenants (id, slug, name, widget_title, widget_color) VALUES
            ('{CUBEGLE}', 'cubegle', 'Cubegle', 'Cubegle Assistant', '#4f46e5'),
            ('{ACME}', 'acme', 'Acme Corp (demo)', 'Acme Helpdesk', '#0f766e');
        REVOKE ALL ON tenants FROM PUBLIC;
    """)

    for table in TENANT_TABLES:
        # A constant default backfills existing rows without a rewrite per row; the function
        # default below then applies to new rows only.
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN tenant_id uuid NOT NULL "
            f"DEFAULT '{CUBEGLE}' REFERENCES tenants(id)"
        )
        op.execute(f"CREATE INDEX {table}_tenant_idx ON {table} (tenant_id)")

    op.execute(f"""
        CREATE FUNCTION rag.app_current_tenant() RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = rag, pg_temp
        AS $$ SELECT tenant_id FROM users WHERE id = app_current_user() $$;

        CREATE FUNCTION rag.app_session_tenant() RETURNS uuid
        LANGUAGE sql STABLE
        AS $$ SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid $$;

        CREATE FUNCTION rag.app_row_tenant() RETURNS uuid
        LANGUAGE sql STABLE
        SET search_path = rag, pg_temp
        AS $$ SELECT coalesce(app_current_tenant(), app_session_tenant(), '{CUBEGLE}'::uuid) $$;

        REVOKE ALL ON FUNCTION {", ".join("rag." + f for f in FUNCTIONS)} FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION {", ".join("rag." + f for f in FUNCTIONS)}
            TO {", ".join(ROLES)};
    """)
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN tenant_id SET DEFAULT app_row_tenant()")

    # Per-tenant unique keys, and targets for the composite foreign keys.
    op.execute("""
        ALTER TABLE users DROP CONSTRAINT users_email_key,
            ADD CONSTRAINT users_tenant_email_key UNIQUE (tenant_id, email),
            ADD CONSTRAINT users_tenant_id_id_key UNIQUE (tenant_id, id);
        ALTER TABLE groups DROP CONSTRAINT groups_name_key,
            ADD CONSTRAINT groups_tenant_name_key UNIQUE (tenant_id, name),
            ADD CONSTRAINT groups_tenant_id_id_key UNIQUE (tenant_id, id);
        ALTER TABLE documents DROP CONSTRAINT documents_source_source_id_key,
            ADD CONSTRAINT documents_tenant_source_key UNIQUE (tenant_id, source, source_id),
            ADD CONSTRAINT documents_tenant_id_id_key UNIQUE (tenant_id, id);
        ALTER TABLE table_catalog DROP CONSTRAINT table_catalog_pkey,
            ADD CONSTRAINT table_catalog_pkey PRIMARY KEY (tenant_id, table_name);
        ALTER TABLE table_sources DROP CONSTRAINT table_sources_pkey,
            ADD CONSTRAINT table_sources_pkey PRIMARY KEY (tenant_id, source_id);
        ALTER TABLE chat_conversations
            ADD CONSTRAINT chat_conversations_tenant_id_key UNIQUE (tenant_id, user_id, id);

        ALTER TABLE user_groups
            ADD CONSTRAINT user_groups_tenant_user_fkey FOREIGN KEY (tenant_id, user_id)
                REFERENCES users (tenant_id, id) ON DELETE CASCADE,
            ADD CONSTRAINT user_groups_tenant_group_fkey FOREIGN KEY (tenant_id, group_id)
                REFERENCES groups (tenant_id, id) ON DELETE CASCADE;
        ALTER TABLE chunks
            ADD CONSTRAINT chunks_tenant_document_fkey FOREIGN KEY (tenant_id, document_id)
                REFERENCES documents (tenant_id, id) ON DELETE CASCADE;
        ALTER TABLE leave_records
            ADD CONSTRAINT leave_records_tenant_user_fkey FOREIGN KEY (tenant_id, user_id)
                REFERENCES users (tenant_id, id) ON DELETE CASCADE;
        ALTER TABLE chat_conversations
            ADD CONSTRAINT chat_conversations_tenant_user_fkey FOREIGN KEY (tenant_id, user_id)
                REFERENCES users (tenant_id, id) ON DELETE CASCADE;
        ALTER TABLE chat_messages
            ADD CONSTRAINT chat_messages_tenant_conversation_fkey
                FOREIGN KEY (tenant_id, user_id, conversation_id)
                REFERENCES chat_conversations (tenant_id, user_id, id) ON DELETE CASCADE;
    """)

    for table in APP_READ_TABLES:
        op.execute(
            f"CREATE POLICY {table}_tenant ON {table} AS RESTRICTIVE FOR SELECT "
            f"TO rag_app, rag_reader USING (tenant_id = {_CURRENT})"
        )
    for table in HISTORY_TABLES:
        op.execute(
            f"CREATE POLICY {table}_tenant ON {table} AS RESTRICTIVE FOR ALL TO rag_app "
            f"USING (tenant_id = {_CURRENT}) WITH CHECK (tenant_id = {_CURRENT})"
        )

    op.execute("""
        ALTER TABLE table_catalog ENABLE ROW LEVEL SECURITY;
        ALTER TABLE table_catalog FORCE ROW LEVEL SECURITY;
        CREATE POLICY table_catalog_owner_write ON table_catalog FOR ALL TO CURRENT_USER
            USING (true) WITH CHECK (true);
        CREATE POLICY table_catalog_ingest_write ON table_catalog FOR ALL TO rag_ingest
            USING (true) WITH CHECK (true);
    """)
    op.execute(
        "CREATE POLICY table_catalog_tenant_read ON table_catalog FOR SELECT TO rag_app "
        f"USING (tenant_id = {_CURRENT})"
    )
    for table in INGEST_TABLES:
        op.execute(
            f"CREATE POLICY {table}_ingest_tenant ON {table} AS RESTRICTIVE FOR ALL "
            f"TO rag_ingest USING (tenant_id = {_SESSION}) WITH CHECK (tenant_id = {_SESSION})"
        )

    op.execute("""
        GRANT SELECT ON tenants TO rag_app;
        GRANT SELECT (id, slug, status) ON tenants TO rag_ingest;
        GRANT SELECT (tenant_id) ON users TO rag_ingest;
    """)


def downgrade() -> None:
    # Only Cubegle existed at 0008: remove every other tenant's rows first.
    op.execute(f"""
        DELETE FROM chat_messages WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM chat_conversations WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM audit_log WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM leave_records WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM table_sources WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM table_catalog WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM chunks WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM documents WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM user_groups WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM groups WHERE tenant_id <> '{CUBEGLE}';
        DELETE FROM users WHERE tenant_id <> '{CUBEGLE}';
    """)
    op.execute("""
        REVOKE SELECT (tenant_id) ON users FROM rag_ingest;
        REVOKE ALL ON tenants FROM rag_app, rag_ingest;
    """)
    for table in INGEST_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_ingest_tenant ON {table}")
    op.execute("""
        DROP POLICY IF EXISTS table_catalog_tenant_read ON table_catalog;
        DROP POLICY IF EXISTS table_catalog_ingest_write ON table_catalog;
        DROP POLICY IF EXISTS table_catalog_owner_write ON table_catalog;
        ALTER TABLE table_catalog NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE table_catalog DISABLE ROW LEVEL SECURITY;
    """)
    for table in (*APP_READ_TABLES, *HISTORY_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant ON {table}")

    op.execute("""
        ALTER TABLE chat_messages DROP CONSTRAINT chat_messages_tenant_conversation_fkey;
        ALTER TABLE chat_conversations DROP CONSTRAINT chat_conversations_tenant_user_fkey,
            DROP CONSTRAINT chat_conversations_tenant_id_key;
        ALTER TABLE leave_records DROP CONSTRAINT leave_records_tenant_user_fkey;
        ALTER TABLE chunks DROP CONSTRAINT chunks_tenant_document_fkey;
        ALTER TABLE user_groups DROP CONSTRAINT user_groups_tenant_user_fkey,
            DROP CONSTRAINT user_groups_tenant_group_fkey;

        ALTER TABLE table_sources DROP CONSTRAINT table_sources_pkey,
            ADD CONSTRAINT table_sources_pkey PRIMARY KEY (source_id);
        ALTER TABLE table_catalog DROP CONSTRAINT table_catalog_pkey,
            ADD CONSTRAINT table_catalog_pkey PRIMARY KEY (table_name);
        ALTER TABLE documents DROP CONSTRAINT documents_tenant_id_id_key,
            DROP CONSTRAINT documents_tenant_source_key,
            ADD CONSTRAINT documents_source_source_id_key UNIQUE (source, source_id);
        ALTER TABLE groups DROP CONSTRAINT groups_tenant_id_id_key,
            DROP CONSTRAINT groups_tenant_name_key,
            ADD CONSTRAINT groups_name_key UNIQUE (name);
        ALTER TABLE users DROP CONSTRAINT users_tenant_id_id_key,
            DROP CONSTRAINT users_tenant_email_key,
            ADD CONSTRAINT users_email_key UNIQUE (email);
    """)
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN tenant_id")
    op.execute(f"DROP FUNCTION {', '.join('rag.' + f for f in FUNCTIONS)}")
    op.execute("DROP TABLE tenants")
