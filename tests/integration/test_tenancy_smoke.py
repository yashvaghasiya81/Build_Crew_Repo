"""Smoke (spec 015): every data table has a tenant, the two tenants are seeded, and password
login looks the email up within the requested tenant (same email, two users)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    LocalJWTProvider,
    SqlUserGroupStore,
    hash_password,
)
from rag.api.main import create_app
from rag.shared import CUBEGLE_TENANT_ID
from tests.conftest import CHAT_JWT_SECRET

ACME = uuid.UUID("00000000-0000-0000-0000-000000000002")
TABLES = (
    "users", "groups", "user_groups", "documents", "chunks", "leave_records", "table_catalog",
    "table_sources", "audit_log", "chat_conversations", "chat_messages",
)  # fmt: skip


@pytest.mark.spec("015", "FR-001", "FR-002", "FR-010")
def test_tenancy_schema_and_login_per_tenant(owner_engine: Engine) -> None:
    with owner_engine.begin() as conn:
        slugs = set(conn.execute(text("SELECT slug FROM tenants")).scalars())
        assert {"cubegle", "acme"} <= slugs
        for table in TABLES:
            nullable = conn.execute(
                text(
                    "SELECT is_nullable FROM information_schema.columns "
                    "WHERE table_schema = 'rag' AND table_name = :t AND column_name = 'tenant_id'"
                ),
                {"t": table},
            ).scalar_one()
            assert nullable == "NO", table
        email = f"same-{uuid.uuid4().hex[:6]}@example.com"
        ids = {}
        for tenant, password in ((CUBEGLE_TENANT_ID, "pw-cubegle"), (ACME, "pw-acme")):
            ids[tenant] = conn.execute(
                text(
                    "INSERT INTO users (tenant_id, email, password_hash) "
                    "VALUES (:t, :e, :h) RETURNING id"
                ),
                {"t": tenant, "e": email, "h": hash_password(password)},
            ).scalar_one()
    try:
        provider = LocalJWTProvider(
            CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
        )
        client = TestClient(create_app(AccessService(provider, SqlUserGroupStore(owner_engine))))

        def me(body: dict[str, str]) -> str:
            r = client.post("/auth/login", json=body)
            assert r.status_code == 200, body
            token = r.json()["access_token"]
            got = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
            return str(got.json()["tenant_id"])

        # No tenant = Cubegle, so existing clients keep working.
        assert me({"email": email, "password": "pw-cubegle"}) == str(CUBEGLE_TENANT_ID)
        assert me({"email": email, "password": "pw-acme", "tenant": "acme"}) == str(ACME)
        wrong = client.post("/auth/login", json={"email": email, "password": "pw-cubegle",
                                                 "tenant": "acme"})  # fmt: skip
        unknown = client.post("/auth/login", json={"email": email, "password": "pw-cubegle",
                                                   "tenant": "nope"})  # fmt: skip
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.content == unknown.content
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE email = :e"), {"e": email})
