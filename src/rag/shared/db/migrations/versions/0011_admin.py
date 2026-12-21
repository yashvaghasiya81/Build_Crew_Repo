"""Admin panel (spec 017): roles, disabled users, an upload queue and the `rag_admin` role.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-21

- `users.role` (admin | member, default member) and `users.disabled`. Both are read from the
  database on every request (invariant 1).
- `document_uploads`: files an admin uploaded, waiting for the ingestion worker (as `rag_ingest`)
  to ingest them through the normal pipeline under source `upload`.
- `rag_admin`: NOLOGIN, NOINHERIT. Granted to `rag_app`, which switches to it with
  `SET LOCAL ROLE rag_admin` after setting `app.user_id`, exactly like `rag_reader`. Every row it
  can see or change belongs to `app_current_tenant()`, the tenant of that user.
- Row-level security is ENABLED (not forced, so the owner, migrations and the seed are unchanged)
  on users, groups, user_groups, tenants and audit_log. The roles that already used them get a
  `*_service` policy `USING (true)`, so what they see is exactly what they saw before (their
  grants still limit them); `rag_admin` gets a `*_admin` policy limited to its tenant.
- documents: `documents_acl` applies TO PUBLIC, so rag_admin also gets a RESTRICTIVE tenant
  policy next to its own permissive one. Chunks go with the FK cascade.

Downgrade removes all of it. The role itself is cluster-wide (other databases may use it), so
only its rights in this database are removed.
"""

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | None = None
depends_on: str | None = None

_CURRENT = "(SELECT rag.app_current_tenant())"
_SESSION = (
    "coalesce((SELECT rag.app_session_tenant()), '00000000-0000-0000-0000-000000000001'::uuid)"
)

# Tables that get RLS here, and the roles that used them before (their view is unchanged).
SERVICE_ROLES = {
    "users": "rag_app, rag_reader, rag_ingest",
    "groups": "rag_app, rag_reader, rag_ingest",
    "user_groups": "rag_app, rag_reader, rag_ingest",
    "tenants": "rag_app, rag_ingest",
}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_admin') THEN
                CREATE ROLE rag_admin NOLOGIN;
            END IF;
        END $$;
        ALTER ROLE rag_admin NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
        GRANT rag_admin TO rag_app;
        GRANT USAGE ON SCHEMA rag TO rag_admin;
    """)

    op.execute("""
        ALTER TABLE users
            ADD COLUMN role text NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
            ADD COLUMN disabled boolean NOT NULL DEFAULT false;
    """)
    op.execute(f"""
        CREATE TABLE document_uploads (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id      uuid NOT NULL DEFAULT rag.app_row_tenant() REFERENCES tenants (id),
            filename       text NOT NULL
                CHECK (filename ~ '^[A-Za-z0-9][A-Za-z0-9 ._-]{{0,120}}\\.(md|txt|pdf|docx)$'),
            content        bytea NOT NULL
                CHECK (octet_length(content) BETWEEN 1 AND {MAX_UPLOAD_BYTES}),
            allowed_emails text[] NOT NULL DEFAULT '{{}}',
            allowed_groups text[] NOT NULL DEFAULT '{{}}',
            status         text NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'ingested', 'failed')),
            reason         text CHECK (reason IS NULL OR char_length(reason) <= 64),
            uploaded_by    uuid,
            created_at     timestamptz NOT NULL DEFAULT now(),
            processed_at   timestamptz,
            UNIQUE (tenant_id, filename)
        );
        REVOKE ALL ON document_uploads FROM PUBLIC;
        ALTER TABLE document_uploads ENABLE ROW LEVEL SECURITY;
        ALTER TABLE document_uploads FORCE ROW LEVEL SECURITY;
        CREATE POLICY document_uploads_owner ON document_uploads FOR ALL TO CURRENT_USER
            USING (true) WITH CHECK (true);
        CREATE POLICY document_uploads_admin ON document_uploads FOR ALL TO rag_admin
            USING (tenant_id = {_CURRENT}) WITH CHECK (tenant_id = {_CURRENT});
        CREATE POLICY document_uploads_ingest ON document_uploads FOR ALL TO rag_ingest
            USING (tenant_id = {_SESSION}) WITH CHECK (tenant_id = {_SESSION});
    """)

    for table, roles in SERVICE_ROLES.items():
        tenant_col = "id" if table == "tenants" else "tenant_id"
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY {table}_service ON {table} FOR ALL TO {roles}
                USING (true) WITH CHECK (true);
            CREATE POLICY {table}_admin ON {table} FOR ALL TO rag_admin
                USING ({tenant_col} = {_CURRENT}) WITH CHECK ({tenant_col} = {_CURRENT});
        """)
    op.execute(f"""
        ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
        CREATE POLICY audit_log_service ON audit_log FOR INSERT TO rag_app WITH CHECK (true);
        CREATE POLICY audit_log_admin ON audit_log FOR SELECT TO rag_admin
            USING (tenant_id = {_CURRENT});

        CREATE POLICY documents_admin ON documents FOR ALL TO rag_admin
            USING (tenant_id = {_CURRENT}) WITH CHECK (tenant_id = {_CURRENT});
        CREATE POLICY documents_admin_tenant ON documents AS RESTRICTIVE FOR ALL TO rag_admin
            USING (tenant_id = {_CURRENT}) WITH CHECK (tenant_id = {_CURRENT});
    """)

    op.execute("""
        GRANT SELECT (id, tenant_id, email, acl_version, role, disabled, created_at),
              INSERT (tenant_id, email, role),
              UPDATE (role, disabled, acl_version) ON users TO rag_admin;
        GRANT SELECT, INSERT, DELETE ON groups, user_groups TO rag_admin;
        GRANT SELECT (id, tenant_id, source, source_id, title, allowed_users, allowed_groups,
                      updated_at), DELETE ON documents TO rag_admin;
        GRANT SELECT (id, tenant_id, filename, allowed_emails, allowed_groups, status, reason,
                      uploaded_by, created_at, processed_at),
              INSERT (tenant_id, filename, content, allowed_emails, allowed_groups, uploaded_by),
              DELETE ON document_uploads TO rag_admin;
        GRANT SELECT, UPDATE (allowed_origins, widget_title, widget_color) ON tenants TO rag_admin;
        GRANT SELECT (tenant_id, created_at, outcome) ON audit_log TO rag_admin;
        GRANT EXECUTE ON FUNCTION rag.app_current_tenant(), rag.app_row_tenant(),
            rag.app_session_tenant(), rag.app_current_user(), rag.app_current_groups()
            TO rag_admin;
        GRANT SELECT, UPDATE (status, reason, processed_at) ON document_uploads TO rag_ingest;
    """)


def downgrade() -> None:
    op.execute("""
        REVOKE ALL ON document_uploads FROM rag_ingest;
        DROP TABLE IF EXISTS document_uploads;
        DROP POLICY IF EXISTS documents_admin ON documents;
        DROP POLICY IF EXISTS documents_admin_tenant ON documents;
        DROP POLICY IF EXISTS audit_log_service ON audit_log;
        DROP POLICY IF EXISTS audit_log_admin ON audit_log;
        ALTER TABLE audit_log DISABLE ROW LEVEL SECURITY;
    """)
    for table in SERVICE_ROLES:
        op.execute(f"""
            DROP POLICY IF EXISTS {table}_service ON {table};
            DROP POLICY IF EXISTS {table}_admin ON {table};
            ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;
        """)
    op.execute("""
        REVOKE ALL ON users, groups, user_groups, documents, tenants, audit_log FROM rag_admin;
        REVOKE ALL ON FUNCTION rag.app_current_tenant(), rag.app_row_tenant(),
            rag.app_session_tenant(), rag.app_current_user(), rag.app_current_groups()
            FROM rag_admin;
        REVOKE USAGE ON SCHEMA rag FROM rag_admin;
        REVOKE rag_admin FROM rag_app;
        ALTER TABLE users DROP COLUMN IF EXISTS disabled, DROP COLUMN IF EXISTS role;
    """)
