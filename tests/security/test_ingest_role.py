"""The ingestion writer role `rag_ingest` is least-privilege (spec 002, FR-065).

Sync parses untrusted files, so the role it runs as must not be a superuser, must not
bypass row-level security, and must never read password hashes or the audit log. It still
has to be able to do its job: write documents and chunks with their access lists and bump
`users.acl_version`. The request roles `rag_app` / `rag_reader` must not change.

Write checks run inside a savepoint that is rolled back, so they leave nothing behind for
the session-scoped `seed` fixture.
"""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from tests.conftest import Seed

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]

_FLAGS = (
    "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = :r"
)


def _execute_then_roll_back(session: Session, sql: str, params: dict[str, Any]) -> None:
    """Run `sql` in a savepoint that is always rolled back, so a statement that wrongly
    succeeds cannot leave rows (or tables) behind for later tests."""
    savepoint = session.begin_nested()
    try:
        session.execute(text(sql), params)
    finally:
        if savepoint.is_active:
            savepoint.rollback()


def _role_flags(engine: Engine, role: str) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(_FLAGS), {"r": role}).one_or_none()


@pytest.mark.spec("002", "FR-065")
def test_ingest_role_is_least_privilege(owner_engine: Engine) -> None:
    row = _role_flags(owner_engine, "rag_ingest")
    assert row is not None, "role rag_ingest does not exist"
    assert row.rolsuper is False
    assert row.rolbypassrls is False
    assert row.rolcreaterole is False
    assert row.rolcreatedb is False


INGEST_FORBIDDEN: list[tuple[str, dict[str, Any]]] = [
    ("SELECT password_hash FROM users", {}),
    ("SELECT * FROM users", {}),
    ("SELECT * FROM audit_log", {}),
    (
        (
            "INSERT INTO audit_log (request_id, route, latency_ms) "
            "VALUES (gen_random_uuid(), 'vector', 1)"
        ),
        {},
    ),
    ("UPDATE users SET password_hash = 'x'", {}),
    ("UPDATE users SET email = email", {}),
    ("CREATE TABLE ingest_probe (id integer)", {}),
]


@pytest.mark.parametrize(
    ("sql", "params"),
    INGEST_FORBIDDEN,
    ids=[
        "read-password-hash",
        "read-all-user-columns",
        "read-audit-log",
        "write-audit-log",
        "write-password-hash",
        "write-email",
        "create-table",
    ],
)
@pytest.mark.spec("002", "FR-065")
def test_ingest_role_cannot_touch_secrets_audit_or_schema(
    seed: Seed, as_role: AsRole, sql: str, params: dict[str, Any]
) -> None:
    with (
        pytest.raises(ProgrammingError, match="permission denied"),
        as_role("rag_ingest", None) as s,
    ):
        _execute_then_roll_back(s, sql, params)


@pytest.mark.spec("002", "FR-065")
def test_ingest_role_can_write_documents_chunks_and_bump_acl_version(
    seed: Seed, as_role: AsRole
) -> None:
    doc_id = uuid.uuid4()
    params = {
        "id": doc_id,
        "sid": f"probe/{doc_id}.md",
        "u": [seed.alice],
        "g": [seed.hr_group],
        "a": seed.alice,
    }
    with as_role("rag_ingest", None) as s:
        savepoint = s.begin_nested()
        try:
            s.execute(
                text(
                    "INSERT INTO documents (id, source, source_id, title, content_hash, "
                    "allowed_users, allowed_groups) "
                    "VALUES (:id, 'local', :sid, :sid, 'h', "
                    "CAST(:u AS uuid[]), CAST(:g AS uuid[]))"
                ),
                params,
            )
            # Chunk ACLs are copied in SQL from the documents row (plan, Data model). Reading
            # documents under RLS evaluates the SELECT policies, so this also needs EXECUTE on
            # app_current_user() / app_current_groups().
            s.execute(
                text(
                    "INSERT INTO chunks (document_id, ordinal, text, allowed_users, "
                    "allowed_groups) "
                    "SELECT d.id, 0, 'probe chunk', d.allowed_users, d.allowed_groups "
                    "FROM documents d WHERE d.id = :id"
                ),
                params,
            )
            s.execute(
                text(
                    "UPDATE chunks c SET allowed_users = d.allowed_users, "
                    "allowed_groups = d.allowed_groups "
                    "FROM documents d WHERE d.id = c.document_id AND d.id = :id"
                ),
                params,
            )
            chunk = s.execute(
                text("SELECT allowed_users, allowed_groups FROM chunks WHERE document_id = :id"),
                params,
            ).one()
            assert list(chunk.allowed_users) == [seed.alice]
            assert list(chunk.allowed_groups) == [seed.hr_group]

            before = s.execute(
                text("SELECT acl_version FROM users WHERE id = :a"), params
            ).scalar_one()
            s.execute(text("UPDATE users SET acl_version = acl_version + 1 WHERE id = :a"), params)
            after = s.execute(
                text("SELECT acl_version FROM users WHERE id = :a"), params
            ).scalar_one()
            assert after == before + 1

            s.execute(text("DELETE FROM documents WHERE id = :id"), params)
            remaining = s.execute(
                text("SELECT count(*) FROM chunks WHERE document_id = :id"), params
            ).scalar_one()
            assert remaining == 0
        finally:
            savepoint.rollback()


@pytest.mark.parametrize("role", ["rag_app", "rag_reader"])
@pytest.mark.spec("002", "FR-065")
def test_request_roles_stay_nosuperuser_nobypassrls(owner_engine: Engine, role: str) -> None:
    row = _role_flags(owner_engine, role)
    assert row is not None
    assert row.rolsuper is False
    assert row.rolbypassrls is False
    assert row.rolcreaterole is False
    assert row.rolcreatedb is False


@pytest.mark.parametrize(
    ("member", "role"),
    [
        ("rag_app", "rag_ingest"),
        ("rag_reader", "rag_ingest"),
        ("rag_ingest", "rag_app"),
        ("rag_ingest", "rag_reader"),
    ],
)
@pytest.mark.spec("002", "FR-065")
def test_request_and_ingest_roles_cannot_switch_into_each_other(
    owner_engine: Engine, member: str, role: str
) -> None:
    with owner_engine.connect() as conn:
        is_member = conn.execute(
            text("SELECT pg_has_role(:m, :r, 'MEMBER')"), {"m": member, "r": role}
        ).scalar_one()
    assert is_member is False


@pytest.mark.spec("002", "FR-065")
def test_ingest_role_is_not_a_member_of_the_owner(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        is_member = conn.execute(
            text("SELECT pg_has_role('rag_ingest', current_user, 'MEMBER')")
        ).scalar_one()
    assert is_member is False
