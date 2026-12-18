"""What each intent label does in the chat pipeline (spec 003 FR-013, FR-014).

The intent model is a fake that returns a fixed label; the real ADK intent agent
(T025) plugs into the same step.
"""

import uuid

import pytest

from rag.assistant import ChatAssistant, responses
from rag.shared import IntentResult
from tests.chat_fakes import CallLog, FakeIntentStep, FakeRetrieveStep, chunk, fake_steps, make_user

USER = make_user(uuid.uuid4())
LEAVE = chunk("The annual leave policy gives 20 days per year.", "Leave policy")
QUESTION = "What is the annual leave policy?"


def _run(label: str, follow_up: str | None = None) -> tuple[object, CallLog]:
    log = CallLog()
    steps = fake_steps(
        log=log,
        intent=FakeIntentStep(log, result=IntentResult(label, 0.9, follow_up)),  # type: ignore[arg-type]
        retriever=FakeRetrieveStep(log, chunks=[LEAVE]),
    )
    return ChatAssistant(**steps).chat(USER, QUESTION), log


@pytest.mark.spec("003", "FR-013")
def test_unclear_question_gets_one_follow_up() -> None:
    result, log = _run("unclear", "Do you mean the leave policy or your leave balance?")
    assert result.kind == "follow_up"  # type: ignore[attr-defined]
    assert result.follow_up is True  # type: ignore[attr-defined]
    assert result.answer == "Do you mean the leave policy or your leave balance?"  # type: ignore[attr-defined]
    assert result.citations == ()  # type: ignore[attr-defined]
    assert "retrieve" not in log.calls
    assert log.calls[-1] == "output"  # the model-written follow-up is checked too

    result, _ = _run("unclear")
    assert result.answer == responses.DEFAULT_FOLLOW_UP  # type: ignore[attr-defined]


@pytest.mark.spec("003", "FR-014")
def test_vector_question_is_answered_from_documents() -> None:
    result, log = _run("vector")
    assert (result.kind, result.route, result.note) == ("answer", "vector", None)  # type: ignore[attr-defined]
    assert log.calls == ["input", "intent", "retrieve", "answer", "output"]


# 003 FR-015 and FR-016 ("both" answered from documents with a note, "sql" not available)
# are superseded by spec 004 FR-035: those routes now run the data route
# (tests/integration/test_chat_sql_route.py).
