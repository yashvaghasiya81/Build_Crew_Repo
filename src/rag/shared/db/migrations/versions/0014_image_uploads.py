"""Image uploads (spec 022 FR-001): `document_uploads.filename` may end in an image type.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22

Downgrade restores the old check as NOT VALID, so image uploads already stored are kept (the
admin can still delete them) while new ones are refused.
"""

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(r"""
        ALTER TABLE rag.document_uploads DROP CONSTRAINT document_uploads_filename_check;
        ALTER TABLE rag.document_uploads ADD CONSTRAINT document_uploads_filename_check CHECK (
            filename ~ '^[A-Za-z0-9][A-Za-z0-9 ._-]{0,120}\.(md|txt|pdf|docx|png|jpg|jpeg)$'
        );
    """)


def downgrade() -> None:
    op.execute(r"""
        ALTER TABLE rag.document_uploads DROP CONSTRAINT document_uploads_filename_check;
        ALTER TABLE rag.document_uploads ADD CONSTRAINT document_uploads_filename_check CHECK (
            filename ~ '^[A-Za-z0-9][A-Za-z0-9 ._-]{0,120}\.(md|txt|pdf|docx)$'
        ) NOT VALID;
    """)
