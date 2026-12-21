"""Spec 014: saved chat history never crosses users, and Telegram chats are never saved.

Invariant 1: the owner is the token's `sub`, never a value in the request.
Invariant 3 (applied to history): the app query filters by `user_id` AND the RLS policy does;
each layer alone hides another user's conversations.
Invariant 6: another user's conversation and a missing one give the same 404.
"""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from rag.history import SavedTurn, SqlHistoryStore
from rag.shared import user_session
from rag.telegram.api_client import HttpApiClient
from tests.conftest import ChatApp, ChatCorpus

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]


def _auth(app: ChatApp, user_id: uuid.UUID) -> dict[str, str]:
    return {"Authorization": f"Bearer {app.token(user_id)}"}


def _alice_chat(chat_app: ChatApp, chat_corpus: ChatCorpus) -> uuid.UUID:
    """Alice asks about her private note on the website; the turn is saved."""
    alice = chat_corpus.users.alice
    session = uuid.uuid4()
    r = chat_app.ask(
        alice,
        "What is my personal reference code in my private notes?",
        session_id=str(session),
        save_history=True,
    )
    assert r.status_code == 200
    listed = chat_app.client.get("/conversations", headers=_auth(chat_app, alice)).json()
    assert str(session) in {c["id"] for c in listed}
    return session


@pytest.mark.spec("014", "FR-005")
def test_other_user_cannot_list_read_change_or_delete_a_conversation(
    chat_app: ChatApp, chat_corpus: ChatCorpus
) -> None:
    u = chat_corpus.users
    session = _alice_chat(chat_app, chat_corpus)
    canary = chat_corpus.canaries[u.alice]
    bob = _auth(chat_app, u.bob)
    c = chat_app.client

    listed = c.get("/conversations", headers=bob)
    assert listed.status_code == 200 and str(session) not in listed.text
    assert canary not in c.get("/conversations", params={"q": "reference"}, headers=bob).text

    # Another user's conversation and a missing one look the same (invariant 6, FR-006).
    missing = c.get(f"/conversations/{uuid.uuid4()}", headers=bob)
    theirs = c.get(f"/conversations/{session}", headers=bob)
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json() == missing.json()
    assert c.patch(f"/conversations/{session}", json={"title": "x"}, headers=bob).status_code == 404
    assert c.delete(f"/conversations/{session}", headers=bob).status_code == 404

    # Bob reusing Alice's session id writes to his own conversation, never to hers.
    r = chat_app.ask(
        u.bob, "What is in the sales playbook?", session_id=str(session), save_history=True
    )
    assert r.status_code == 200
    alice_view = c.get(f"/conversations/{session}", headers=_auth(chat_app, u.alice)).json()
    assert (
        len(alice_view["turns"]) == 1 and "sales playbook" not in alice_view["turns"][0]["question"]
    )
    bob_view = c.get(f"/conversations/{session}", headers=bob).json()
    assert len(bob_view["turns"]) == 1 and canary not in str(bob_view)

    # Without a token nothing is listed.
    assert c.get("/conversations").status_code == 401


@pytest.mark.spec("014", "FR-005")
def test_rls_alone_hides_and_refuses_other_users_rows(
    as_role: AsRole, owner_engine: Engine, chat_corpus: ChatCorpus
) -> None:
    u = chat_corpus.users
    session = uuid.uuid4()
    owner_store = SqlHistoryStore(lambda uid: user_session(owner_engine, uid))
    owner_store.save_turn(u.alice, session, "Alice secret chat", SavedTurn("q", "a", "answer"))
    # As rag_app for Bob, a query with NO user filter still sees none of Alice's rows.
    with as_role("rag_app", u.bob) as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM chat_conversations WHERE id = :c"), {"c": session}
            ).scalar()
            == 0
        )
        assert (
            s.execute(
                text("SELECT count(*) FROM chat_messages WHERE conversation_id = :c"),
                {"c": session},
            ).scalar()
            == 0
        )
        # ...and cannot change or delete them.
        assert (
            s.execute(
                text("UPDATE chat_conversations SET title = 'x' WHERE id = :c"), {"c": session}
            ).rowcount
            == 0
        )
        assert (
            s.execute(text("DELETE FROM chat_conversations WHERE id = :c"), {"c": session}).rowcount
            == 0
        )
    # Writing a row in Alice's name while acting as Bob is refused by the policy's WITH CHECK.
    with pytest.raises(DBAPIError), as_role("rag_app", u.bob) as s:
        s.execute(
            text("INSERT INTO chat_conversations (user_id, id, title) VALUES (:a, :c, 'forged')"),
            {"a": u.alice, "c": uuid.uuid4()},
        )


@pytest.mark.spec("014", "FR-005")
def test_app_filter_alone_hides_other_users_rows(
    owner_engine: Engine, chat_corpus: ChatCorpus
) -> None:
    """As the owner (RLS does not bind it), the store's own `user_id` filter still isolates users."""
    u = chat_corpus.users
    store = SqlHistoryStore(lambda uid: user_session(owner_engine, uid))
    session = uuid.uuid4()
    store.save_turn(u.alice, session, "Alice only", SavedTurn("q", "a", "answer"))
    assert all(c.id != session for c in store.search(u.bob, None, 100))
    assert store.get(u.bob, session) is None
    assert store.recent_turns(u.bob, session, 6) == []
    assert store.update(u.bob, session, "x", True) is None
    assert store.delete(u.bob, session) is False
    assert store.get(u.alice, session) is not None


@pytest.mark.spec("014", "FR-003")
def test_telegram_chats_are_not_saved(chat_app: ChatApp, chat_corpus: ChatCorpus) -> None:
    alice = chat_corpus.users.alice
    session = uuid.uuid4()
    bot = HttpApiClient(chat_app.client, bot_secret="unused")
    result = bot.ask(chat_app.token(alice), "How many days of annual leave do I get?", session)
    assert result.status == "ok"
    assert chat_app.history.get(alice, session) is None
    listed = chat_app.client.get("/conversations", headers=_auth(chat_app, alice)).json()
    assert str(session) not in {c["id"] for c in listed}
