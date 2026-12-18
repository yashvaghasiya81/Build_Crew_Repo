"""`/chat` logs never contain the question, the answer, chunk text or canaries
(spec 003 FR-007)."""

import uuid

import pytest

from rag.assistant import ChatAssistant, ChatFailed
from rag.shared import configure_logging
from tests.chat_fakes import FakeRetrieveStep, chunk, fake_steps, make_user

CANARY = "CANARY-ALICE-5e1f0a2b"
QUESTION = f"What does the reference code {CANARY} in the annual leave policy mean?"
CHUNK_TEXT = f"Annual leave policy: reference code {CANARY} marks carry-over days."


@pytest.mark.spec("003", "FR-007")
@pytest.mark.parametrize("fail", [False, True])
def test_chat_logs_never_contain_question_answer_or_chunk_text(
    capsys: pytest.CaptureFixture[str], fail: bool
) -> None:
    configure_logging("DEBUG")
    retriever = FakeRetrieveStep(chunks=[chunk(CHUNK_TEXT, "Leave policy")])
    steps = fake_steps(retriever=retriever)
    if fail:
        steps["answerer"].error = RuntimeError(f"model echoed {CHUNK_TEXT}")
    assistant = ChatAssistant(**steps)

    if fail:
        with pytest.raises(ChatFailed):
            assistant.chat(make_user(uuid.uuid4()), QUESTION)
    else:
        result = assistant.chat(make_user(uuid.uuid4()), QUESTION)
        assert result.kind == "answer"

    logs = capsys.readouterr().out
    assert "chat" in logs  # the request was logged...
    for secret in (CANARY, QUESTION, CHUNK_TEXT, "carry-over", "reference code"):
        assert secret not in logs  # ...without any of its text
