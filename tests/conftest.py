"""Database fixtures shared by integration and security tests.

Set TEST_ADMIN_DATABASE_URL to a superuser URL (e.g. the compose `rag_owner` on the
`postgres` database). The fixtures create a throwaway `rag_test` database, run the
Alembic migrations, and seed two users. Tests that need the database are skipped when
the variable is unset; CI always sets it.

Tests connect as the owner and switch with `SET LOCAL ROLE rag_app` / `rag_reader`,
so row-level security is checked for the real roles without needing their passwords.
"""

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from rag.shared.db import normalize_url, user_session

TEST_DB = "rag_test"
REPO_ROOT = Path(__file__).resolve().parents[1]
ROLES = {"rag_app": "SET LOCAL ROLE rag_app", "rag_reader": "SET LOCAL ROLE rag_reader"}


@dataclass(frozen=True)
class Seed:
    alice: uuid.UUID
    bob: uuid.UUID
    hr_group: uuid.UUID
    alice_doc: uuid.UUID
    bob_doc: uuid.UUID
    hr_doc: uuid.UUID


@pytest.fixture(scope="session")
def owner_engine() -> Iterator[Engine]:
    admin_url = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if not admin_url:
        if os.environ.get("CI"):
            pytest.fail("TEST_ADMIN_DATABASE_URL must be set in CI; DB tests may not skip")
        pytest.skip("TEST_ADMIN_DATABASE_URL not set")

    admin = create_engine(normalize_url(admin_url), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {TEST_DB}"))
    admin.dispose()

    test_url = make_url(normalize_url(admin_url)).set(database=TEST_DB)
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option(
        "sqlalchemy.url", test_url.render_as_string(hide_password=False).replace("%", "%%")
    )
    command.upgrade(cfg, "head")

    engine = create_engine(test_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def seed(owner_engine: Engine) -> Seed:
    s = Seed(*(uuid.uuid4() for _ in range(6)))
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(:a, 'alice@example.com', 'x'), (:b, 'bob@example.com', 'x')"
            ),
            {"a": s.alice, "b": s.bob},
        )
        conn.execute(text("INSERT INTO groups (id, name) VALUES (:g, 'hr')"), {"g": s.hr_group})
        conn.execute(
            text("INSERT INTO user_groups (user_id, group_id) VALUES (:a, :g)"),
            {"a": s.alice, "g": s.hr_group},
        )
        docs = [
            (s.alice_doc, "alice-private", [s.alice], []),
            (s.bob_doc, "bob-private", [s.bob], []),
            (s.hr_doc, "hr-policy", [], [s.hr_group]),
        ]
        for doc_id, title, users, groups in docs:
            params = {"id": doc_id, "t": title, "u": users, "g": groups}
            conn.execute(
                text(
                    "INSERT INTO documents (id, source, source_id, title, "
                    "allowed_users, allowed_groups) "
                    "VALUES (:id, 'local', :t, :t, CAST(:u AS uuid[]), CAST(:g AS uuid[]))"
                ),
                params,
            )
            conn.execute(
                text(
                    "INSERT INTO chunks (document_id, ordinal, text, "
                    "allowed_users, allowed_groups) "
                    "VALUES (:id, 0, :t, CAST(:u AS uuid[]), CAST(:g AS uuid[]))"
                ),
                params,
            )
        conn.execute(
            text(
                "INSERT INTO leave_records (user_id, leave_type, start_date, end_date, days) "
                "VALUES (:a, 'annual', '2026-03-02', '2026-03-03', 2), "
                "(:b, 'sick', '2026-04-06', '2026-04-06', 1)"
            ),
            {"a": s.alice, "b": s.bob},
        )
    return s


@pytest.fixture
def as_role(owner_engine: Engine) -> object:
    """`with as_role("rag_app", user_id) as session:` runs as that role and user."""

    @contextmanager
    def _as_role(role: str, user_id: uuid.UUID | None) -> Iterator[Session]:
        if user_id is None:
            with Session(owner_engine) as session, session.begin():
                session.execute(text(ROLES[role]))
                yield session
            return
        with user_session(owner_engine, user_id) as session:
            session.execute(text(ROLES[role]))
            yield session

    return _as_role
