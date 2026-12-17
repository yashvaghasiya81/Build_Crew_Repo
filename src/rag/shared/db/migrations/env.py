"""Alembic environment. Migrations run as the owner role, never as rag_app."""

import os

from alembic import context
from sqlalchemy import create_engine

from rag.shared.db import normalize_url


def _url() -> str:
    url = context.config.get_main_option("sqlalchemy.url") or os.environ.get(
        "MIGRATION_DATABASE_URL"
    )
    if not url:
        raise RuntimeError("Set MIGRATION_DATABASE_URL to the owner role's database URL")
    return normalize_url(url)


def run_migrations_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as connection:
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("Offline migrations are not supported")
run_migrations_online()
