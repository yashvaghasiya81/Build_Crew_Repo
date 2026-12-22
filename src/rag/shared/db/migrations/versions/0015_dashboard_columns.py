"""Company dashboard (spec 023 FR-001): four more audit columns for the admin role.

`rag_admin` could read when and how a request ended; the dashboard also needs how long it took,
its route, whether it came from the cache, and the user id (only to count people). Its row
policy still limits it to the admin's own tenant, and it still cannot read SQL text, chunk or
document ids.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-22
"""

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | None = None
depends_on: str | None = None

_COLUMNS = "latency_ms, route, cache_hit, user_id"


def upgrade() -> None:
    op.execute(f"GRANT SELECT ({_COLUMNS}) ON rag.audit_log TO rag_admin")


def downgrade() -> None:
    op.execute(f"REVOKE SELECT ({_COLUMNS}) ON rag.audit_log FROM rag_admin")
