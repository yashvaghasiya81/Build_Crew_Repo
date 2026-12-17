import uuid

from fastapi.testclient import TestClient

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
    hash_password,
)
from rag.api.main import create_app


def _client() -> TestClient:
    store = InMemoryUserGroupStore()
    store.add_user(uuid.uuid4(), "a@example.com", hash_password("pw"))
    provider = LocalJWTProvider("k" * 32, ttl_minutes=15, revocations=InMemoryRevocationStore())
    return TestClient(create_app(AccessService(provider, store)))


def test_healthz_needs_no_auth() -> None:
    resp = _client().get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_login_returns_bearer_token() -> None:
    resp = _client().post("/auth/login", json={"email": "a@example.com", "password": "pw"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["access_token"]


def test_login_rejects_missing_fields() -> None:
    assert _client().post("/auth/login", json={"email": "a@example.com"}).status_code == 422


def test_logout_without_token_is_401() -> None:
    assert _client().post("/auth/logout").status_code == 401
