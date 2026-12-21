"""Audit: allow the `catalog` intent ("which documents can I access?", spec 013).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21

Only widens the CHECK on `audit_log.intent`; `route` is free text and needs no change.
"""

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None

_OLD = "('vector', 'sql', 'both', 'unclear')"
_NEW = "('vector', 'sql', 'both', 'unclear', 'catalog')"


def _set_check(values: str) -> None:
    op.execute("ALTER TABLE rag.audit_log DROP CONSTRAINT audit_log_intent_check")
    op.execute(
        "ALTER TABLE rag.audit_log ADD CONSTRAINT audit_log_intent_check "
        f"CHECK (intent IS NULL OR intent IN {values})"
    )


def upgrade() -> None:
    _set_check(_NEW)


def downgrade() -> None:
    op.execute("UPDATE rag.audit_log SET intent = 'unclear' WHERE intent = 'catalog'")
    _set_check(_OLD)
