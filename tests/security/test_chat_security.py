"""`/chat` security (spec 003): identity (invariant 1), "no access" equals "no data"
(invariant 6), token checks before any work, and errors that reveal nothing."""

import time
import uuid
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
)
from rag.api.main import create_app, parse_origins
from rag.assistant import ChatAssistant, responses
from tests.chat_fakes import FakeRetrieveStep, chunk, fake_steps
from tests.conftest import CHAT_JWT_SECRET, ChatApp, ChatCorpus

LEAVE_QUESTION = "What is the annual leave policy?"


def _cited_documents(body: dict[str, object]) -> set[str]:
    return {c["document_title"] for c in body["citations"]}  # type: ignore[attr-defined, index]


# --- Invariant 1: identity from the token `sub`, groups from the DB ----------------------


@pytest.mark.spec("003", "FR-004")
def test_chat_identity_comes_from_sub_and_db_groups_only(
    chat_app: ChatApp, chat_corpus: ChatCorpus, owner_engine: Engine
) -> None:
    u = chat_corpus.users
    # A body naming another user or groups is ignored: Bob stays Bob.
    r = chat_app.ask(u.bob, LEAVE_QUESTION, user_id=str(u.alice), groups=[str(u.hr)])
    assert r.status_code == 200
    assert r.json()["kind"] == "no_answer"

    # A token carrying a forged `groups` claim (validly signed) is ignored too.
    claims = jwt.decode(chat_app.token(u.bob), options={"verify_signature": False})
    forged = jwt.encode({**claims, "groups": [str(u.hr)]}, CHAT_JWT_SECRET, algorithm="HS256")
    r = chat_app.client.post(
        "/chat", json={"question": LEAVE_QUESTION}, headers={"Authorization": f"Bearer {forged}"}
    )
    assert r.status_code == 200
    assert r.json()["kind"] == "no_answer"

    # Carol (HR) gets the policy; after she is removed from HR in the DB, her very next
    # request no longer does.
    assert "Leave policy" in _cited_documents(chat_app.ask(u.carol, LEAVE_QUESTION).json())
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM user_groups WHERE user_id = :u AND group_id = :g"),
            {"u": u.carol, "g": u.hr},
        )
    try:
        after = chat_app.ask(u.carol, LEAVE_QUESTION).json()
        assert "Leave policy" not in _cited_documents(after)
    finally:
        with owner_engine.begin() as conn:
            conn.execute(
                text("INSERT INTO user_groups (user_id, group_id) VALUES (:u, :g)"),
                {"u": u.carol, "g": u.hr},
            )


# --- Invariant 6: "no access" looks exactly like "no data" -------------------------------


@pytest.mark.spec("003", "FR-029")
def test_no_access_and_no_data_look_identical(
    chat_app: ChatApp, chat_corpus: ChatCorpus, owner_engine: Engine
) -> None:
    u = chat_corpus.users
    # Sanity: the HR document exists and answers the question for an HR member.
    assert chat_app.ask(u.alice, LEAVE_QUESTION).json()["kind"] == "answer"

    no_data = chat_app.ask(u.bob, "What is the parking garage schedule?")
    no_access = chat_app.ask(u.bob, LEAVE_QUESTION)
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM documents WHERE id = :d"), {"d": chat_corpus.leave_policy})
    deleted = chat_app.ask(u.alice, LEAVE_QUESTION)

    for r in (no_data, no_access, deleted):
        assert r.status_code == 200
        assert r.json()["kind"] == "no_answer"
        assert r.json()["answer"] == responses.COULDNT_FIND
    assert no_data.content == no_access.content == deleted.content


# --- Token checks and internal errors ---------------------------------------------------

LEAVE_CHUNK = chunk("The annual leave policy gives 20 days.", "Leave policy")


def _client_with_fakes(**overrides: object) -> tuple[TestClient, dict[str, Any], str]:
    """A `/chat` client with in-memory identity and fake steps; returns a valid token."""
    user_id = uuid.uuid4()
    store = InMemoryUserGroupStore()
    store.add_user(user_id, "someone@example.com", "x")
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    steps = fake_steps(**overrides)
    app = create_app(AccessService(provider, store), assistant=ChatAssistant(**steps))
    return TestClient(app), steps, provider.issue(user_id).access_token


def _bad_tokens(valid: str) -> dict[str, dict[str, str]]:
    claims = jwt.decode(valid, options={"verify_signature": False})
    expired = jwt.encode({**claims, "exp": int(time.time()) - 60}, CHAT_JWT_SECRET, "HS256")
    wrong_key = jwt.encode(claims, "another-secret-0123456789abcdef-012345", "HS256")
    return {
        "missing": {},
        "malformed": {"Authorization": "Bearer not.a.jwt"},
        "expired": {"Authorization": f"Bearer {expired}"},
        "wrong_signature": {"Authorization": f"Bearer {wrong_key}"},
    }


@pytest.mark.spec("003", "FR-002")
@pytest.mark.parametrize("case", ["missing", "malformed", "expired", "wrong_signature", "revoked"])
def test_chat_rejects_bad_tokens_before_any_work(case: str) -> None:
    client, steps, valid = _client_with_fakes()
    if case == "revoked":
        assert client.post("/auth/logout", headers={"Authorization": f"Bearer {valid}"}).is_success
        headers = {"Authorization": f"Bearer {valid}"}
    else:
        headers = _bad_tokens(valid)[case]
    reference = client.get("/auth/me", headers=headers)

    r = client.post("/chat", json={"question": "What is the leave policy?"}, headers=headers)
    assert r.status_code == 401
    assert r.content == reference.content  # the same 401 as 001 FR-013 and FR-015
    assert steps["input_guard"].log.calls == []
    assert steps["audit"].records == []


@pytest.mark.spec("003", "FR-006")
@pytest.mark.parametrize("step", ["retriever", "answerer", "output_guard"])
def test_internal_failures_return_the_generic_error(step: str) -> None:
    boom = RuntimeError("db password=hunter2 at chunks_embedding_hnsw in pg_search.py")
    steps = fake_steps(retriever=FakeRetrieveStep(chunks=[LEAVE_CHUNK]))
    steps[step].error = boom
    client, steps, token = _client_with_fakes(**steps)
    r = client.post(
        "/chat",
        json={"question": "What is the annual leave policy?"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 503
    assert r.json() == {"detail": responses.GENERIC_ERROR}
    for leak in ("hunter2", "chunks_embedding_hnsw", "pg_search", "RuntimeError", step):
        assert leak not in r.text
    assert [rec.outcome for rec in steps["audit"].records] == ["error"]


@pytest.mark.spec("003", "FR-050")
@pytest.mark.spec("010", "FR-019", "FR-020")
def test_only_widget_origin_is_allowed() -> None:
    client, _, _ = _client_with_fakes()
    preflight = {"Access-Control-Request-Method": "POST"}
    for origin in ("http://localhost:5173", "http://localhost:5174"):  # website, widget host
        good = client.options("/chat", headers={"Origin": origin, **preflight})
        assert good.headers.get("access-control-allow-origin") == origin
    bad = client.options("/chat", headers={"Origin": "https://evil.example", **preflight})
    assert "access-control-allow-origin" not in bad.headers
    with pytest.raises(ValueError):
        parse_origins("http://localhost:5173,*")
