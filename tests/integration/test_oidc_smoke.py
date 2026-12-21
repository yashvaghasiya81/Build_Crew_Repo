"""Smoke (spec 016): sign-in settings are published per tenant, and the password switch works."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    LocalJWTProvider,
    OidcVerifier,
    SqlUserGroupStore,
)
from rag.api.main import create_app
from tests.conftest import CHAT_JWT_SECRET


def _client(owner_engine: Engine, password_login: bool) -> TestClient:
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    verifier = OidcVerifier("build-crew", "https://idp.test/kc", "http://keycloak:8080/kc")
    access = AccessService(provider, SqlUserGroupStore(owner_engine), oidc=verifier)
    return TestClient(create_app(access, password_login=password_login))


@pytest.mark.spec("016", "FR-008", "FR-009")
def test_sso_config_and_password_switch(owner_engine: Engine) -> None:
    on = _client(owner_engine, password_login=True)
    assert on.get("/auth/config").json() == {"password_login": True, "sso": True}
    cfg = on.get("/auth/sso/config", params={"tenant": "acme"}).json()
    assert cfg["issuer"] == "https://idp.test/kc/realms/acme"
    assert cfg["client_id"] == "build-crew"
    assert cfg["authorization_endpoint"].startswith(cfg["issuer"])
    assert cfg["origin_allowed"] is False
    assert on.get("/auth/sso/config", params={"tenant": "no-such-co"}).status_code == 404
    assert on.get("/auth/sso/config", params={"tenant": "Bad Slug"}).status_code == 404

    off = _client(owner_engine, password_login=False)
    assert off.get("/auth/config").json()["password_login"] is False
    refused = off.post("/auth/login", json={"email": f"{uuid.uuid4()}@x.com", "password": "x"})
    assert refused.status_code == 403
