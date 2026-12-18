"""SQL route (spec 004): deny dangerous functions to rag_reader, audit the data route.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-18

1. Function privileges (spec 004 FR-026). Built-in functions are executable by PUBLIC and
   rag_reader is a member of PUBLIC, so revoking from rag_reader alone would change
   nothing. EXECUTE is revoked from PUBLIC on every overload of the deny set below; then
   `set_config(text, text, boolean)` is granted back to rag_app, which needs it to set
   `app.user_id` (user_session) and the HNSW settings (retrieval). rag_reader does not
   inherit rag_app's grants (membership goes the other way), so generated SQL, which runs
   after `SET LOCAL ROLE rag_reader`, can call none of them. This is the database layer
   under the sqlglot validator, not a replacement for it.

   The list is a constant here, not read from configs/rag_config.yaml, so migrations stay
   reproducible; the FR-026 check compares the two.

2. `audit_log` gains the data route's fields (FR-075). No row values are ever stored.
"""

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

DENIED_FUNCTIONS = (
    "pg_sleep",
    "pg_sleep_for",
    "pg_sleep_until",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "set_config",
    "query_to_xml",
    "query_to_xmlschema",
    "query_to_xml_and_xmlschema",
    "cursor_to_xml",
    "pg_terminate_backend",
    "pg_cancel_backend",
)
# Families matched by LIKE: large objects, dblink (only if the extension is installed),
# and the *_to_xml functions that run a query given as text.
DENIED_PATTERNS = (
    "lo\\_%",
    "dblink%",
    "table\\_to\\_xml%",
    "schema\\_to\\_xml%",
    "database\\_to\\_xml%",
    "cursor\\_to\\_xml%",
)

# Not executable by PUBLIC in a stock Postgres 16 (superuser or pg_read_server_files /
# pg_write_server_files only): downgrade must never grant these to PUBLIC.
NEVER_PUBLIC = (
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "lo_import",
    "lo_export",
)

REJECT_REASONS = (
    "not_single_statement",
    "not_select",
    "data_modifying",
    "select_into",
    "row_lock",
    "off_catalog_table",
    "table_function",
    "qualified_function",
    "denied_function",
)


def _for_each_denied(action: str, skip: tuple[str, ...] = ()) -> str:
    """A DO block running `action` (with %s for the regprocedure) on every overload."""
    names = ", ".join(f"'{n}'" for n in DENIED_FUNCTIONS)
    likes = " OR ".join(f"p.proname LIKE '{p}'" for p in DENIED_PATTERNS)
    skipped = ", ".join(f"'{n}'" for n in skip) or "''"
    return f"""
        DO $$
        DECLARE fn regprocedure;
        BEGIN
            FOR fn IN
                SELECT p.oid::regprocedure FROM pg_proc p
                WHERE (p.proname IN ({names}) OR {likes})
                  AND p.proname NOT IN ({skipped})
            LOOP
                EXECUTE format('{action}', fn);
            END LOOP;
        END
        $$;
    """


def upgrade() -> None:
    op.execute(_for_each_denied("REVOKE EXECUTE ON FUNCTION %s FROM PUBLIC"))
    op.execute("GRANT EXECUTE ON FUNCTION pg_catalog.set_config(text, text, boolean) TO rag_app")

    reasons = ", ".join(f"'{r}'" for r in REJECT_REASONS)
    op.execute(f"""
        ALTER TABLE audit_log
            ADD COLUMN sql_reject_reason text
                CHECK (sql_reject_reason IS NULL OR sql_reject_reason IN ({reasons})),
            ADD COLUMN sql_row_count integer CHECK (sql_row_count IS NULL OR sql_row_count >= 0),
            ADD COLUMN fallback text
                CHECK (fallback IS NULL OR fallback IN ('vector_to_sql', 'sql_to_vector')),
            ADD COLUMN routes_run text[] NOT NULL DEFAULT '{{}}';
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE audit_log
            DROP COLUMN IF EXISTS routes_run,
            DROP COLUMN IF EXISTS fallback,
            DROP COLUMN IF EXISTS sql_row_count,
            DROP COLUMN IF EXISTS sql_reject_reason;
    """)
    op.execute("REVOKE EXECUTE ON FUNCTION pg_catalog.set_config(text, text, boolean) FROM rag_app")
    op.execute(_for_each_denied("GRANT EXECUTE ON FUNCTION %s TO PUBLIC", skip=NEVER_PUBLIC))
