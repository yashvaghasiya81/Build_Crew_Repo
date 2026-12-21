"""Smoke test of the saved chat history route (spec 014): a website chat is saved, listed,
searched, opened, renamed, pinned and deleted; a reopened chat keeps its context."""

import uuid

from fastapi.testclient import TestClient

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
)
from rag.api.main import create_app
from rag.assistant import ChatAssistant, ChatHistory, HistoryBackedConversation
from rag.history import InMemoryHistoryStore
from rag.shared import Turn
from tests.chat_fakes import chunk, fake_steps

SECRET = "history-smoke-secret-0123456789abcdef-0123"


class EmptyLive:
    """Redis memory after its TTL: it has nothing."""

    def load(self, user_id: uuid.UUID, session_id: uuid.UUID) -> list[Turn]:
        return []

    def append(self, user_id: uuid.UUID, session_id: uuid.UUID, turn: Turn) -> None:
        return None


def test_history_round_trip_and_reopened_chat_keeps_context() -> None:
    user_id = uuid.uuid4()
    store = InMemoryUserGroupStore()
    store.add_user(user_id, "h@example.com", "x")
    provider = LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    history = ChatHistory(InMemoryHistoryStore())
    steps = fake_steps()
    steps["retriever"].chunks = [chunk("Annual leave is 20 days per year.", "Leave policy")]
    steps["conversation"] = HistoryBackedConversation(EmptyLive(), history, turns=6)
    app = create_app(
        AccessService(provider, store), assistant=ChatAssistant(**steps), history=history
    )
    client = TestClient(app)
    auth = {"Authorization": f"Bearer {provider.issue(user_id).access_token}"}
    session = str(uuid.uuid4())

    # Saved only when asked (the website and widget ask; Telegram does not).
    q = "How many days of annual leave do I get?"
    assert (
        client.post("/chat", json={"question": q, "session_id": session}, headers=auth).status_code
        == 200
    )
    assert client.get("/conversations", headers=auth).json() == []
    body = {"question": q, "session_id": session, "save_history": True}
    assert client.post("/chat", json=body, headers=auth).status_code == 200

    listed = client.get("/conversations", headers=auth).json()
    assert [c["id"] for c in listed] == [session]
    assert listed[0]["title"] == q and listed[0]["pinned"] is False
    assert client.get("/conversations", params={"q": "ANNUAL"}, headers=auth).json()
    assert client.get("/conversations", params={"q": "payroll"}, headers=auth).json() == []

    detail = client.get(f"/conversations/{session}", headers=auth).json()
    assert detail["turns"][0]["question"] == q
    assert "20 days" in detail["turns"][0]["answer"]
    assert detail["turns"][0]["citations"][0]["document_title"] == "Leave policy"

    # Reopened after Redis expired: the follow-up still sees the saved turn (FR-008).
    follow = {"question": "And carry over?", "session_id": session, "save_history": True}
    assert client.post("/chat", json=follow, headers=auth).status_code == 200
    assert steps["intent"].seen_history[-1] == [Turn(q, detail["turns"][0]["answer"])]
    assert len(client.get(f"/conversations/{session}", headers=auth).json()["turns"]) == 2

    r = client.patch(
        f"/conversations/{session}", json={"title": "Leave", "pinned": True}, headers=auth
    )
    assert r.json()["title"] == "Leave" and r.json()["pinned"] is True
    blank = client.patch(f"/conversations/{session}", json={"title": "  "}, headers=auth)
    assert blank.status_code == 422

    assert client.delete(f"/conversations/{session}", headers=auth).status_code == 204
    assert client.get(f"/conversations/{session}", headers=auth).status_code == 404
    assert client.get("/conversations", headers=auth).json() == []
