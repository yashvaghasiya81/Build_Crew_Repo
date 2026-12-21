"""A separate database per tenant (spec 020): the directory's part of the schema.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-21

Every database (the directory `rag_assistant` and each tenant database `rag_<slug>`) runs the
same migrations, so these objects exist everywhere; they are used in the directory only.

- `tenants.database_name`: the tenant's own database. NULL = the tenant's rows are in this
  database (the shared model: tests, and the state before a tenant is moved).
- `user_directory`: user id -> tenant id, so a request (which knows only the token `sub`) finds
  the user's tenant database. `rag_app` reads it and adds a row when an admin adds a user.
- Widget settings are edited in the directory by `rag_app` (spec 020 FR-004): it may update
  only the widget columns, and a RESTRICTIVE policy limits it to the tenant in `app.tenant_id`,
  which the API sets from the admin's own database row. Unset means no row (fail closed).
"""

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE rag.tenants ADD COLUMN database_name text
            CHECK (database_name IS NULL OR database_name ~ '^rag_[a-z0-9_]{1,50}$');
        GRANT SELECT (database_name) ON rag.tenants TO rag_ingest;

        CREATE TABLE rag.user_directory (
            user_id   uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES rag.tenants (id) ON DELETE CASCADE
        );
        REVOKE ALL ON rag.user_directory FROM PUBLIC;
        GRANT SELECT, INSERT ON rag.user_directory TO rag_app;

        GRANT UPDATE (allowed_origins, widget_title, widget_color) ON rag.tenants TO rag_app;
        CREATE POLICY tenants_app_widget ON rag.tenants AS RESTRICTIVE FOR UPDATE TO rag_app
            USING (id = (SELECT rag.app_session_tenant()))
            WITH CHECK (id = (SELECT rag.app_session_tenant()));
    """)


def downgrade() -> None:
    op.execute("""
        DROP POLICY IF EXISTS tenants_app_widget ON rag.tenants;
        REVOKE UPDATE (allowed_origins, widget_title, widget_color) ON rag.tenants FROM rag_app;
        DROP TABLE IF EXISTS rag.user_directory;
        REVOKE SELECT (database_name) ON rag.tenants FROM rag_ingest;
        ALTER TABLE rag.tenants DROP COLUMN IF EXISTS database_name;
    """)
