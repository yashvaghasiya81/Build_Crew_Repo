"""Row-level security and role privileges: the database itself isolates users.

These checks query with NO app-side filter on purpose: RLS must hold even when the
application forgets to filter (security invariant 3).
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


def _titles(session: Session, table: str) -> set[str]:
    query = {"chunks": "SELECT text FROM chunks", "documents": "SELECT title FROM documents"}
    return {row[0] for row in session.execute(text(query[table]))}


@pytest.mark.parametrize("role", ["rag_app", "rag_reader"])
@pytest.mark.spec("001", "FR-005")
def test_roles_cannot_bypass_rls(owner_engine: Engine, role: str) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).one()
    assert row.rolsuper is False
    assert row.rolbypassrls is False


# Spec 002 adds `table_sources` (ingestion bookkeeping); it must be RLS-forced as well.
_SPEC_002_FR_065 = pytest.mark.spec("002", "FR-065")


@pytest.mark.parametrize(
    "table",
    [
        "documents",
        "chunks",
        "leave_records",
        pytest.param("table_sources", marks=_SPEC_002_FR_065),
    ],
)
@pytest.mark.spec("001", "FR-006")
def test_rls_is_forced_even_for_the_owner(owner_engine: Engine, table: str) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :t"),
            {"t": table},
        ).one()
    assert row.relrowsecurity is True
    assert row.relforcerowsecurity is True


@pytest.mark.parametrize("table", ["chunks", "documents"])
@pytest.mark.spec("001", "FR-007")
def test_user_sees_only_own_and_group_rows(seed: Seed, as_role: AsRole, table: str) -> None:
    with as_role("rag_app", seed.alice) as s:
        assert _titles(s, table) == {"alice-private", "hr-policy"}
    with as_role("rag_app", seed.bob) as s:
        assert _titles(s, table) == {"bob-private"}


@pytest.mark.parametrize("table", ["chunks", "documents"])
@pytest.mark.spec("001", "FR-008")
def test_no_user_set_means_no_rows(seed: Seed, as_role: AsRole, table: str) -> None:
    with as_role("rag_app", None) as s:
        assert _titles(s, table) == set()


@pytest.mark.spec("001", "FR-008")
def test_unknown_user_sees_nothing(seed: Seed, as_role: AsRole) -> None:
    with as_role("rag_app", uuid.uuid4()) as s:
        assert _titles(s, "chunks") == set()


@pytest.mark.spec("001", "FR-009")
def test_sql_reader_sees_only_own_leave_records(seed: Seed, as_role: AsRole) -> None:
    with as_role("rag_reader", seed.alice) as s:
        rows = s.execute(text("SELECT user_id, leave_type FROM leave_records")).all()
    assert [(r.user_id, r.leave_type) for r in rows] == [(seed.alice, "annual")]


@pytest.mark.spec("001", "FR-011")
def test_removed_group_takes_effect_on_next_request(
    seed: Seed, as_role: AsRole, owner_engine: Engine
) -> None:
    with as_role("rag_app", seed.alice) as s:
        assert "hr-policy" in _titles(s, "chunks")

    params = {"a": seed.alice, "g": seed.hr_group}
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM user_groups WHERE user_id = :a AND group_id = :g"), params)
    try:
        with as_role("rag_app", seed.alice) as s:
            assert _titles(s, "chunks") == {"alice-private"}
    finally:
        with owner_engine.begin() as conn:
            conn.execute(
                text("INSERT INTO user_groups (user_id, group_id) VALUES (:a, :g)"), params
            )


FORBIDDEN: list[Any] = [
    (
        "rag_app",
        "INSERT INTO chunks (document_id, ordinal, text) SELECT id, 9, 'x' FROM documents",
        {},
    ),
    ("rag_app", "UPDATE users SET acl_version = acl_version + 1", {}),
    ("rag_app", "SELECT * FROM audit_log", {}),
    ("rag_app", "SELECT * FROM leave_records", {}),
    ("rag_reader", "SELECT password_hash FROM users", {}),
    ("rag_reader", "SELECT * FROM chunks", {}),
    ("rag_reader", "DELETE FROM leave_records", {}),
    # Spec 002: the request roles get no access at all to ingestion bookkeeping.
    pytest.param("rag_app", "SELECT * FROM table_sources", {}, marks=_SPEC_002_FR_065),
    pytest.param("rag_reader", "SELECT * FROM table_sources", {}, marks=_SPEC_002_FR_065),
]


@pytest.mark.parametrize(("role", "sql", "params"), FORBIDDEN)
@pytest.mark.spec("001", "FR-010")
def test_role_lacks_privilege(
    seed: Seed, as_role: AsRole, role: str, sql: str, params: dict[str, Any]
) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"), as_role(role, seed.alice) as s:
        s.execute(text(sql), params)
