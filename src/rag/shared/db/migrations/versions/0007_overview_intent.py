"""Audit: allow the `overview` intent (questions about a whole area of documents, spec 013).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21
"""

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None

_OLD = "('vector', 'sql', 'both', 'unclear', 'catalog')"
_NEW = "('vector', 'sql', 'both', 'unclear', 'catalog', 'overview')"


def _set_check(values: str) -> None:
    op.execute("ALTER TABLE rag.audit_log DROP CONSTRAINT audit_log_intent_check")
    op.execute(
        "ALTER TABLE rag.audit_log ADD CONSTRAINT audit_log_intent_check "
        f"CHECK (intent IS NULL OR intent IN {values})"
    )


def upgrade() -> None:
    _set_check(_NEW)


def downgrade() -> None:
    op.execute("UPDATE rag.audit_log SET intent = 'vector' WHERE intent = 'overview'")
    _set_check(_OLD)
