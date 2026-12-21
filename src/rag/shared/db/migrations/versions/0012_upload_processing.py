"""Instant upload ingestion (spec 019 FR-004): upload status `processing`.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-21

`document_uploads.status` may now be `processing` while the worker ingests it. Downgrade puts
any `processing` row back to `pending` (the next sync takes it again) and restores the check.
"""

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE document_uploads DROP CONSTRAINT document_uploads_status_check;
        ALTER TABLE document_uploads ADD CONSTRAINT document_uploads_status_check
            CHECK (status IN ('pending', 'processing', 'ingested', 'failed'));
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE document_uploads SET status = 'pending' WHERE status = 'processing';
        ALTER TABLE document_uploads DROP CONSTRAINT document_uploads_status_check;
        ALTER TABLE document_uploads ADD CONSTRAINT document_uploads_status_check
            CHECK (status IN ('pending', 'ingested', 'failed'));
    """)
