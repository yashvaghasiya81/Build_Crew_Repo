"""`/chat` rejects empty, blank and too-long questions before any work (spec 003 FR-003)."""

import uuid

import pytest
from fastapi.testclient import TestClient

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
)
from rag.api.main import create_app
from rag.assistant import ChatAssistant, responses
from tests.chat_fakes import fake_steps

SECRET = "validation-test-secret-0123456789abcdef-01"


@pytest.fixture
def setup() -> tuple[TestClient, dict[str, object], dict[str, str]]:
    user_id = uuid.uuid4()
    store = InMemoryUserGroupStore()
    store.add_user(user_id, "v@example.com", "x")
    provider = LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    steps = fake_steps()
    app = create_app(AccessService(provider, store), assistant=ChatAssistant(**steps))
    headers = {"Authorization": f"Bearer {provider.issue(user_id).access_token}"}
    return TestClient(app), steps, headers


@pytest.mark.spec("003", "FR-003")
@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": "   \n\t "},
        {"question": "x" * 2001},
        {"question": 42},
        {"question": None},
        {},
        {"question": "ok", "session_id": "not-a-uuid"},
    ],
)
def test_empty_or_too_long_question_is_rejected(
    setup: tuple[TestClient, dict[str, object], dict[str, str]], body: dict[str, object]
) -> None:
    client, steps, headers = setup
    r = client.post("/chat", json=body, headers=headers)
    assert r.status_code == 422
    assert r.json() == {"detail": responses.INVALID_QUESTION}  # never echoes the input
    assert steps["input_guard"].log.calls == []  # type: ignore[attr-defined]
    assert steps["audit"].records == []  # type: ignore[attr-defined]


def test_max_length_question_is_accepted(
    setup: tuple[TestClient, dict[str, object], dict[str, str]],
) -> None:
    client, _, headers = setup
    assert client.post("/chat", json={"question": "x" * 2000}, headers=headers).status_code == 200


def test_chat_without_assistant_is_the_generic_error() -> None:
    user_id = uuid.uuid4()
    store = InMemoryUserGroupStore()
    store.add_user(user_id, "v@example.com", "x")
    provider = LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    client = TestClient(create_app(AccessService(provider, store)))
    headers = {"Authorization": f"Bearer {provider.issue(user_id).access_token}"}
    r = client.post("/chat", json={"question": "hello"}, headers=headers)
    assert (r.status_code, r.json()) == (503, {"detail": responses.GENERIC_ERROR})
