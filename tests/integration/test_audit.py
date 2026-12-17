import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from rag.shared.audit import AuditRecord, write_audit
from tests.conftest import Seed

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]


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
