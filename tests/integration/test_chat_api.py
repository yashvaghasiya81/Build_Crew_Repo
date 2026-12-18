"""`POST /chat` end to end over real retrieval and DB identity, with fake guardrails,
intent and answer model (spec 003)."""

import pytest

from tests.conftest import ChatApp, ChatCorpus


@pytest.mark.spec("003", "FR-001")
def test_chat_returns_answer_citations_and_route(
    chat_app: ChatApp, chat_corpus: ChatCorpus
) -> None:
    r = chat_app.ask(chat_corpus.users.alice, "What is the annual leave policy?")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"kind", "answer", "citations", "route", "follow_up", "note"}
    assert body["kind"] == "answer"
    assert body["route"] == "vector"
    assert body["follow_up"] is False
    assert body["note"] is None
    assert "20 days" in body["answer"]
    assert body["citations"]
    for citation in body["citations"]:
        # `kind` added by spec 004 (document | table); a document answer cites documents.
        assert set(citation) == {"kind", "document_title", "excerpt"}
        assert citation["kind"] == "document"
    assert "Leave policy" in {c["document_title"] for c in body["citations"]}
