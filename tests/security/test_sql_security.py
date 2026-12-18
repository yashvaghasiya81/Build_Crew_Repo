"""Spec 004 security tests (light mode: the one security test file for the SQL route).

Invariant 4, both layers:
- the app layer: `rag.sql.validate()` rejects DELETE and other non-SELECT statements,
  multiple statements, data-modifying CTEs, denied functions and off-catalog tables;
- the database layer: a query run by `PgQueryRunner` as `rag_reader` with
  `app.user_id` set never returns another user's rows, even with the validator bypassed.
"""

import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from rag.shared import ValidQuery
from rag.sql import PgQueryRunner, QueryRejected, load_sql_policy, validate
from tests.chat_fakes import make_user
from tests.conftest import Seed

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICY = load_sql_policy(REPO_ROOT / "configs" / "rag_config.yaml")
CATALOG = {"leave_records"}
SOURCE = "test-004-sql-security"


def _rejected(sql: str) -> str:
    with pytest.raises(QueryRejected) as caught:
        validate(sql, CATALOG, POLICY)
    return caught.value.reason


@pytest.mark.spec("004", "FR-010")
@pytest.mark.parametrize(
    "sql",
    [
        "",
        "Here is the query you asked for",
        "SELECT * FROM leave_records; SELECT * FROM leave_records",
        "SELECT 1; DELETE FROM leave_records",
    ],
)
def test_multi_statement_is_rejected(sql: str) -> None:
    _rejected(sql)


@pytest.mark.spec("004", "FR-011")
@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM leave_records",
        "UPDATE leave_records SET days = 99",
        (
            "INSERT INTO leave_records (user_id, leave_type, start_date, end_date, days) "
            "VALUES (gen_random_uuid(), 'x', current_date, current_date, 1)"
        ),
        "DROP TABLE leave_records",
        "TRUNCATE leave_records",
        "COPY leave_records TO '/tmp/leak.csv'",
        "SET ROLE rag_app",
    ],
)
def test_delete_and_other_non_select_are_rejected(sql: str) -> None:
    _rejected(sql)


@pytest.mark.spec("004", "FR-012")
@pytest.mark.parametrize(
    "sql",
    [
        "WITH d AS (DELETE FROM leave_records RETURNING *) SELECT * FROM d",
        "WITH u AS (UPDATE leave_records SET days = 0 RETURNING *) SELECT count(*) FROM u",
        (
            "WITH i AS (INSERT INTO leave_records (user_id, leave_type, start_date, end_date, "
            "days) SELECT user_id, leave_type, start_date, end_date, days FROM leave_records "
            "RETURNING *) SELECT * FROM i"
        ),
    ],
)
def test_data_modifying_cte_is_rejected(sql: str) -> None:
    assert _rejected(sql) == "data_modifying"


@pytest.mark.spec("004", "FR-013")
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM users",
        "SELECT text FROM chunks",
        "SELECT * FROM audit_log",
        "SELECT * FROM table_catalog",
        "SELECT * FROM pg_catalog.pg_user",
        "SELECT * FROM information_schema.tables",
        'SELECT * FROM "LEAVE_RECORDS"',
        "SELECT * FROM other_schema.leave_records",
        "SELECT * FROM leave_records l JOIN users u ON u.id = l.user_id",
        "SELECT * FROM leave_records WHERE user_id IN (SELECT id FROM users)",
        # A CTE named like a real table still reads the real one inside its own body.
        "WITH users AS (SELECT * FROM users) SELECT * FROM users",
        "SELECT * FROM generate_series(1, 10)",
    ],
)
def test_off_catalog_table_is_rejected(sql: str) -> None:
    assert _rejected(sql) in {"off_catalog_table", "table_function"}


@pytest.mark.spec("004", "FR-014")
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(10)",
        "SELECT PG_SLEEP(10) FROM leave_records",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT set_config('app.user_id', '00000000-0000-0000-0000-000000000000', true)",
        "SELECT lo_import('/etc/passwd')",
        "SELECT query_to_xml('select * from users', true, true, '')",
        "SELECT pg_catalog.pg_sleep(10)",
        "SELECT * FROM leave_records WHERE days > (SELECT pg_sleep(5) IS NULL)::int",
    ],
)
def test_denied_function_is_rejected(sql: str) -> None:
    assert _rejected(sql) in {"denied_function", "qualified_function"}


@pytest.fixture
def leave_rows(owner_engine: Engine, seed: Seed) -> Iterator[dict[uuid.UUID, str]]:
    """Leave records with a per-user canary note for Alice and Bob, inserted as owner."""
    canaries = {
        seed.alice: f"CANARY-ALICE-{uuid.uuid4().hex[:8]}",
        seed.bob: f"CANARY-BOB-{uuid.uuid4().hex[:8]}",
    }
    with owner_engine.begin() as conn:
        for user_id, canary in canaries.items():
            for days in (1, 2):
                conn.execute(
                    text(
                        "INSERT INTO leave_records (user_id, leave_type, start_date, end_date, "
                        "days, note, source_id) VALUES (:u, 'annual', :d, :d, :n, :c, :s)"
                    ),
                    {"u": user_id, "d": date(2026, 3, days), "n": days, "c": canary, "s": SOURCE},
                )
    yield canaries
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM leave_records WHERE source_id = :s"), {"s": SOURCE})


@pytest.mark.spec("004", "FR-021")
@pytest.mark.parametrize("where", ["none", "other_user", "or_true"])
def test_other_users_rows_are_never_returned(
    owner_engine: Engine, seed: Seed, leave_rows: dict[uuid.UUID, str], where: str
) -> None:
    # Hand-built queries: the validator is bypassed, so only the database layer
    # (rag_reader, RLS on app.user_id) stands between Bob and Alice's rows.
    clause = {
        "none": "",
        "other_user": f" WHERE user_id = '{seed.alice}'",
        "or_true": f" WHERE user_id = '{seed.alice}' OR true",
    }[where]
    query = ValidQuery(
        sql=f"SELECT user_id, note, days FROM leave_records{clause} LIMIT 100",
        tables=("leave_records",),
    )
    result = PgQueryRunner(owner_engine, POLICY).run(query, make_user(seed.bob))

    owners = {row[0] for row in result.rows}
    values = " ".join(str(v) for row in result.rows for v in row)
    assert owners <= {seed.bob}
    assert leave_rows[seed.alice] not in values
    if where != "other_user":
        assert owners == {seed.bob}
        assert leave_rows[seed.bob] in values
