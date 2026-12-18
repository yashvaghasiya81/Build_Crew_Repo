import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from rag.shared.audit import AuditRecord, write_audit
from tests.conftest import Seed

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]


@pytest.mark.spec("001", "FR-016")
def test_app_role_writes_one_audit_record_per_request(
    seed: Seed, as_role: AsRole, owner_engine: Engine
) -> None:
    request_id = uuid.uuid4()
    record = AuditRecord(
        request_id=request_id,
        user_id=seed.alice,
        route="vector",
        document_ids=[seed.alice_doc],
        model="test-model",
        guardrail_actions={"masked": ["EMAIL_ADDRESS"]},
        latency_ms=120,
    )
    with as_role("rag_app", seed.alice) as s:
        write_audit(s, record)

    with owner_engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM audit_log WHERE request_id = :r"), {"r": request_id}
        ).one()
    assert row.user_id == seed.alice
    assert row.route == "vector"
    assert row.document_ids == [seed.alice_doc]
    assert row.guardrail_actions == {"masked": ["EMAIL_ADDRESS"]}
    assert row.latency_ms == 120


def test_chat_audit_columns_round_trip(seed: Seed, as_role: AsRole, owner_engine: Engine) -> None:
    """Spec 003 migration 0003: intent, confidence, models, outcome and cache_hit."""
    request_id = uuid.uuid4()
    record = AuditRecord(
        request_id=request_id,
        user_id=seed.alice,
        route="vector",
        latency_ms=80,
        intent="vector",
        intent_confidence=0.75,
        models=("provider/intent-model", "provider/answer-model"),
        outcome="no_answer",
        cache_hit=True,
    )
    with as_role("rag_app", seed.alice) as s:
        write_audit(s, record)

    with owner_engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM audit_log WHERE request_id = :r"), {"r": request_id}
        ).one()
    assert row.intent == "vector"
    assert row.intent_confidence == pytest.approx(0.75)
    assert row.models == ["provider/intent-model", "provider/answer-model"]
    assert row.outcome == "no_answer"
    assert row.cache_hit is True


# --- Spec 003: one audit record per /chat request, whatever the outcome ---------------


@pytest.mark.spec("003", "FR-005")
@pytest.mark.parametrize("outcome", ["answer", "no_answer", "refused", "follow_up", "error"])
def test_chat_writes_one_audit_record_per_request(
    seed: Seed, as_role: AsRole, owner_engine: Engine, outcome: str
) -> None:
    from contextlib import contextmanager

    from rag.assistant import ChatAssistant, ChatFailed, DbAuditWriter
    from rag.shared import IntentResult
    from tests.chat_fakes import (
        FakeInputGuard,
        FakeIntentStep,
        FakeRetrieveStep,
        chunk,
        fake_steps,
        make_user,
    )

    @contextmanager
    def sessions(user_id: uuid.UUID):  # type: ignore[no-untyped-def]
        with as_role("rag_app", user_id) as s:
            yield s

    leave = chunk("The annual leave policy gives 20 days.", "Leave policy")
    overrides: dict[str, object] = {"retriever": FakeRetrieveStep(chunks=[leave])}
    question = "What is the annual leave policy?"
    if outcome == "no_answer":
        question = "Where is the parking garage?"
    elif outcome == "refused":
        overrides["input_guard"] = FakeInputGuard(refuse=True)
    elif outcome == "follow_up":
        overrides["intent"] = FakeIntentStep(result=IntentResult("unclear", 0.3))
    elif outcome == "error":
        overrides["retriever"] = FakeRetrieveStep(error=RuntimeError("boom"))
    assistant = ChatAssistant(**{**fake_steps(**overrides), "audit": DbAuditWriter(sessions)})

    def count() -> int:
        with owner_engine.connect() as conn:
            return int(
                conn.execute(
                    text("SELECT count(*) FROM audit_log WHERE user_id = :u"), {"u": seed.bob}
                ).scalar_one()
            )

    before = count()
    if outcome == "error":
        with pytest.raises(ChatFailed):
            assistant.chat(make_user(seed.bob), question)
    else:
        assistant.chat(make_user(seed.bob), question)
    assert count() == before + 1
    with owner_engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM audit_log WHERE user_id = :u ORDER BY id DESC LIMIT 1"),
            {"u": seed.bob},
        ).one()
    assert row.outcome == outcome
    assert row.latency_ms >= 0
