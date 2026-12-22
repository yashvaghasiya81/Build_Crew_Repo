"""Single sign-on (spec 016): link users to their identity provider's subject.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-21

- `users.oidc_subject`: the `sub` of the user's ID token at their tenant's issuer, unique per
  tenant. Written once, on the first SSO sign-in, by `rag_app` (column-level UPDATE grant), and
  only where it is still NULL (the store's WHERE clause).
- `users.password_hash` becomes nullable: an SSO-only user has no password and can never sign in
  with one.

Downgrade gives password-less users an unusable hash ('!', which no password verifies), then
restores NOT NULL and drops the column.
"""

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users ADD COLUMN oidc_subject text
            CHECK (oidc_subject IS NULL OR char_length(oidc_subject) BETWEEN 1 AND 255);
        ALTER TABLE users ADD CONSTRAINT users_tenant_oidc_subject_key
            UNIQUE (tenant_id, oidc_subject);
        ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL;
        GRANT UPDATE (oidc_subject) ON users TO rag_app;
    """)


def downgrade() -> None:
    op.execute("""
        REVOKE UPDATE (oidc_subject) ON users FROM rag_app;
        UPDATE users SET password_hash = '!' WHERE password_hash IS NULL;
        ALTER TABLE users ALTER COLUMN password_hash SET NOT NULL;
        ALTER TABLE users DROP CONSTRAINT users_tenant_oidc_subject_key;
        ALTER TABLE users DROP COLUMN oidc_subject;
    """)
