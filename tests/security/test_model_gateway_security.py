"""Model gateway (spec 021): the operator's status page is not public and holds only counts."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
)
from rag.api.main import create_app
from rag.assistant import ChatAssistant
from rag.shared import LimitBook, ModelRouter, TaskRoute
from rag.shared.llm import TaskModel
from tests.chat_fakes import fake_steps
from tests.conftest import CHAT_JWT_SECRET

SECRET = "alice-salary-question"


class Reply(BaseModel):
    text: str


class Backend:
    def call(self, model_id: str, instruction: str, user_content: str, *_: Any) -> str:
        return '{"text": "' + SECRET + '"}'


@pytest.mark.spec("021", "FR-008")
def test_status_is_hidden_and_holds_only_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "the-key")
    model = TaskModel("gemini", "m1")
    router = ModelRouter({"answer": TaskRoute(model, model)}, Backend(), limits=LimitBook())
    router.complete("answer", "write", SECRET, Reply)
    provider = LocalJWTProvider(CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    client = TestClient(
        create_app(
            AccessService(provider, InMemoryUserGroupStore()),
            ChatAssistant(**fake_steps(), model_status=router.status),
        )
    )
    assert client.get("/ops/models").status_code == 404
    page = client.get("/ops/models", headers={"X-Ops-Page": "1"})
    assert page.status_code == 200
    assert page.json()["limits"][0]["answered"] == 1
    text = json.dumps(page.json())
    assert SECRET not in text and "the-key" not in text
