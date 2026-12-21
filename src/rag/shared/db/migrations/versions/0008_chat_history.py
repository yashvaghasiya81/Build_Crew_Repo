"""Saved chat history for the website and the widget (spec 014).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21

Two tables, both keyed by the owner's `user_id`:
- `chat_conversations` (PK `user_id, id`): one row per conversation; `id` is the client's
  session id, so the same id sent by another user is simply a different row (FR-005).
- `chat_messages`: one row per question and its guarded answer.

Both have RLS forced with one policy, `user_id = app_current_user()`, for reads AND writes,
so `rag_app` can only see or change the current user's rows even if the app query were wrong.
"""

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None

TABLES = ("chat_conversations", "chat_messages")


def upgrade() -> None:
    op.execute("""
        CREATE TABLE chat_conversations (
            user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            id          uuid NOT NULL,
            title       text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
            pinned      boolean NOT NULL DEFAULT false,
            created_at  timestamptz NOT NULL DEFAULT now(),
            updated_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, id)
        );
        CREATE INDEX chat_conversations_recent ON chat_conversations (user_id, updated_at DESC);

        CREATE TABLE chat_messages (
            id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id          uuid NOT NULL,
            conversation_id  uuid NOT NULL,
            question         text NOT NULL,
            answer           text NOT NULL,
            kind             text NOT NULL,
            note             text,
            citations        jsonb NOT NULL DEFAULT '[]',
            created_at       timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (user_id, conversation_id)
                REFERENCES chat_conversations (user_id, id) ON DELETE CASCADE
        );
        CREATE INDEX chat_messages_conversation ON chat_messages (user_id, conversation_id, id);
    """)
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_owner ON {table} FOR ALL TO rag_app "
            "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
        )
        # FORCE binds the table owner too (migrations, tests as owner): give it full access.
        op.execute(
            f"CREATE POLICY {table}_owner_write ON {table} FOR ALL TO CURRENT_USER "
            "USING (true) WITH CHECK (true)"
        )
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO rag_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS chat_messages, chat_conversations")
