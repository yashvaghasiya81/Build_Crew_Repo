"""Chat audit (spec 003): per-request intent, models, outcome and cache hit.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18

Adds five columns to `audit_log` so every `/chat` request leaves one queryable record
(spec 003 FR-005, FR-040, FR-056). No question or answer text is stored. Grants and RLS
are unchanged: `rag_app` may still only INSERT into `audit_log`.
"""

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None

OUTCOMES = ("answer", "follow_up", "no_answer", "refused", "not_available", "withheld", "error")


def upgrade() -> None:
    outcomes = ", ".join(f"'{o}'" for o in OUTCOMES)
    op.execute(f"""
        ALTER TABLE audit_log
            ADD COLUMN intent            text,
            ADD COLUMN intent_confidence real
                CHECK (intent_confidence IS NULL OR intent_confidence BETWEEN 0 AND 1),
            ADD COLUMN models            text[] NOT NULL DEFAULT '{{}}',
            ADD COLUMN outcome           text NOT NULL DEFAULT 'answer'
                CHECK (outcome IN ({outcomes})),
            ADD COLUMN cache_hit         boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT audit_log_intent_check
                CHECK (intent IS NULL OR intent IN ('vector', 'sql', 'both', 'unclear'));
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE audit_log
            DROP CONSTRAINT IF EXISTS audit_log_intent_check,
            DROP COLUMN IF EXISTS cache_hit,
            DROP COLUMN IF EXISTS outcome,
            DROP COLUMN IF EXISTS models,
            DROP COLUMN IF EXISTS intent_confidence,
            DROP COLUMN IF EXISTS intent;
    """)
