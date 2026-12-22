"""Smoke test for the SQL route (spec 004 FR-001): a data question gets an answer from the
asking user's own rows, citing the table.

The intent, SQL-writing and answer models are deterministic fakes (the answer fake
echoes every row it is given); the data route itself is real: catalog read, sqlglot
validation, and execution as `rag_reader` with RLS on `rag_test`.
"""

import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from rag.assistant import ChatAssistant
from rag.shared import IntentResult
from rag.sql import build_data_route
from tests.chat_fakes import CallLog, FakeIntentStep, FakeQueryWriter, fake_steps, make_user
from tests.conftest import Seed

RAG_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "rag_config.yaml"
SOURCE = "test-004-sql-smoke"
QUESTION = "How many leave days did I take this year?"
# What the SQL agent would write: no user filter (RLS scopes the rows), no LIMIT (forced).
GENERATED_SQL = "SELECT leave_type, days, note FROM leave_records ORDER BY start_date"
DESCRIPTION = "Each user's leave: type, dates and number of days taken."


@pytest.fixture
def leave_data(owner_engine: Engine, seed: Seed) -> Iterator[dict[uuid.UUID, str]]:
    notes = {
        seed.alice: f"alice-note-{uuid.uuid4().hex[:6]}",
        seed.bob: f"bob-note-{uuid.uuid4().hex[:6]}",
    }
    days = {seed.alice: 3, seed.bob: 7}
    with owner_engine.begin() as conn:
        added_catalog = conn.execute(
            text(
                "INSERT INTO table_catalog (table_name, description, columns, owner_column) "
                "VALUES ('leave_records', :d, CAST(:c AS jsonb), 'user_id') "
                "ON CONFLICT (tenant_id, table_name) DO NOTHING RETURNING table_name"
            ),
            {"d": DESCRIPTION, "c": '[{"name": "days", "type": "numeric"}]'},
        ).first()
        for user_id, note in notes.items():
            conn.execute(
                text(
                    "INSERT INTO leave_records (user_id, leave_type, start_date, end_date, "
                    "days, note, source_id) VALUES (:u, 'annual', :d, :d, :n, :c, :s)"
                ),
                {"u": user_id, "d": date(2026, 2, 1), "n": days[user_id], "c": note, "s": SOURCE},
            )
    yield notes
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM leave_records WHERE source_id = :s"), {"s": SOURCE})
        if added_catalog is not None:
            conn.execute(text("DELETE FROM table_catalog WHERE table_name = 'leave_records'"))


def test_sql_question_gets_answer_from_own_rows(
    owner_engine: Engine, seed: Seed, leave_data: dict[uuid.UUID, str]
) -> None:
    writer = FakeQueryWriter({QUESTION: GENERATED_SQL})
    log = CallLog()
    assistant = ChatAssistant(
        **fake_steps(
            log=log,
            intent=FakeIntentStep(log, result=IntentResult("sql", 0.95, models=("fake/intent",))),
            data_route=build_data_route(owner_engine, writer, RAG_CONFIG),
        )
    )

    for me, other in ((seed.alice, seed.bob), (seed.bob, seed.alice)):
        result = assistant.chat(make_user(me), QUESTION)
        assert (result.kind, result.route) == ("answer", "sql")
        assert leave_data[me] in result.answer
        assert leave_data[other] not in result.answer
        assert [c.kind for c in result.citations] == ["table"]
        assert result.citations[0].excerpt == ""

    # The SQL agent was shown the catalog, never a row value.
    shown = " ".join(str(t) for _, tables in writer.seen for t in tables)
    assert "leave_records" in shown
    assert not any(note in shown for note in leave_data.values())
    assert "retrieve" not in log.calls  # rows were found: no fallback to documents
