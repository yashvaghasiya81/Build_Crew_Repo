"""Smoke (spec 017): an admin's flows work end to end, as rag_admin and then rag_ingest."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text

from rag.access import AccessService, InMemoryRevocationStore, LocalJWTProvider, SqlUserGroupStore
from rag.admin import AdminService, SqlAdminStore
from rag.api.main import create_app
from rag.ingestion.connectors.upload import UploadConnector
from rag.ingestion.service import sync
from rag.ingestion.sql_store import SqlIngestionStore
from rag.shared import CUBEGLE_TENANT_ID
from tests.conftest import CHAT_JWT_SECRET
from tests.ingestion_fakes import FakeEmbedder


@pytest.mark.spec("017", "FR-004", "FR-006", "FR-007", "FR-009", "FR-010", "FR-011")
def test_admin_flows(
    owner_engine: Engine, ingest_conn: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    tag = uuid.uuid4().hex[:8]
    with owner_engine.begin() as conn:
        admin = conn.execute(
            text(
                "INSERT INTO users (tenant_id, email, password_hash, role) "
                "VALUES (:t, :e, 'x', 'admin') RETURNING id"
            ),
            {"t": CUBEGLE_TENANT_ID, "e": f"lead-{tag}@example.com"},
        ).scalar_one()
        # The fixed seed admin of other tests must not count as "another admin" here:
        others = conn.execute(
            text("SELECT count(*) FROM users WHERE tenant_id = :t AND role = 'admin' AND id <> :a"),
            {"t": CUBEGLE_TENANT_ID, "a": admin},
        ).scalar_one()
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    # The widget snippet reads only the public address; CI has no `.env` to load it from.
    monkeypatch.setattr(
        "rag.api.main.get_settings", lambda: SimpleNamespace(public_url="https://chat.example.com")
    )
    app = create_app(
        AccessService(provider, SqlUserGroupStore(owner_engine)),
        admin_service=AdminService(SqlAdminStore(owner_engine)),
        password_login=True,
        widget_origin="http://localhost:5173",
        cors_ttl_seconds=0,
    )
    c = TestClient(app)
    h = {"Authorization": f"Bearer {provider.issue(admin).access_token}"}
    assert c.get("/auth/me", headers=h).json()["role"] == "admin"

    # FR-004: add a user (no password; SSO links them by verified email); duplicates refused.
    email = f"newbie-{tag}@example.com"
    new = c.post("/admin/users", headers=h, json={"email": email.upper()})
    assert new.status_code == 201 and new.json()["email"] == email
    assert new.json()["role"] == "member"
    assert c.post("/admin/users", headers=h, json={"email": email}).status_code == 409
    assert c.post("/admin/users", headers=h, json={"email": "not-an-email"}).status_code == 422
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT password_hash FROM users WHERE email = :e"), {"e": email}
            ).scalar_one()
            is None
        )

    # FR-006: no self-disable, no self-demotion; disabling another user works.
    me = c.patch(f"/admin/users/{admin}", headers=h, json={"disabled": True})
    assert me.status_code == 409
    newbie = new.json()["id"]
    assert c.patch(f"/admin/users/{newbie}", headers=h, json={"disabled": True}).json()["disabled"]
    assert c.patch(f"/admin/users/{newbie}", headers=h, json={"disabled": False}).status_code == 200

    # Groups and membership.
    group = c.post("/admin/groups", headers=h, json={"name": f"Ops {tag}"}).json()["id"]
    assert c.put(f"/admin/groups/{group}/members/{newbie}", headers=h).status_code == 204
    assert (
        newbie
        in next(g for g in c.get("/admin/groups", headers=h).json() if g["id"] == group)["members"]
    )

    # FR-007: upload → pending → the ingestion sync (as rag_ingest) → ingested for that group.
    name = f"ops-guide-{tag}.md"
    bad = c.post(
        "/admin/documents",
        headers=h,
        files={"file": ("x.exe", b"MZ", "application/octet-stream")},
        data={"groups": group},
    )
    assert bad.status_code == 422
    up = c.post(
        "/admin/documents",
        headers=h,
        files={
            "file": (name, b"# Ops guide\n\nRestart the widget server nightly.", "text/markdown")
        },
        data={"groups": group},
    )
    assert up.status_code == 202, up.text
    listed = c.get("/admin/documents", headers=h).json()
    assert any(d["title"] == name and d["status"] == "pending" for d in listed)

    connector = UploadConnector(ingest_conn, CUBEGLE_TENANT_ID)
    report = sync(
        connector,
        SqlIngestionStore(ingest_conn, source="upload"),
        FakeEmbedder(),
        chunk_size=510,
        overlap=64,
    )
    connector.mark_results(report)
    assert report.added >= 1, report.to_dict()
    doc = next(d for d in c.get("/admin/documents", headers=h).json() if d["title"] == name)
    assert doc["kind"] == "document" and doc["source"] == "upload" and doc["groups"] == [group]
    assert c.delete(f"/admin/documents/{doc['id']}", headers=h).status_code == 204
    assert all(d["title"] != name for d in c.get("/admin/documents", headers=h).json())

    # FR-009 / FR-011: widget settings; a newly allowed website passes CORS, others don't.
    site = f"https://shop-{tag}.example"
    assert (
        c.put(
            "/admin/widget",
            headers=h,
            json={"allowed_origins": ["http://evil.example"], "title": "x", "color": "#000000"},
        ).status_code
        == 422
    )
    w = c.put(
        "/admin/widget",
        headers=h,
        json={"allowed_origins": [site + "/"], "title": "Cubegle Assistant", "color": "#4F46E5"},
    ).json()
    assert w["allowed_origins"] == [site] and w["color"] == "#4f46e5"
    assert w["widget_key"] in w["snippet"]
    assert "https://chat.example.com/widget.js" in w["snippet"]
    pre = {"Access-Control-Request-Method": "POST"}
    assert (
        c.options("/chat", headers={**pre, "Origin": site}).headers.get(
            "access-control-allow-origin"
        )
        == site
    )
    assert (
        "access-control-allow-origin"
        not in c.options("/chat", headers={**pre, "Origin": "https://other.example"}).headers
    )
    assert c.options("/chat", headers={**pre, "Origin": "http://localhost:5173"}).status_code == 200

    # FR-010: usage is counts only.
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_log (tenant_id, request_id, user_id, route, latency_ms, outcome) "
                "VALUES (:t, :r, :u, 'vector', 5, 'answer')"
            ),
            {"t": CUBEGLE_TENANT_ID, "r": uuid.uuid4(), "u": admin},
        )
    usage = c.get("/admin/usage", headers=h).json()
    assert (
        usage
        and usage[-1]["questions"] >= 1
        and set(usage[-1]) == {"day", "questions", "answered", "no_answer", "refused"}
    )
    assert c.get("/admin/usage?days=0", headers=h).status_code == 422

    # FR-006: the last active admin can't lose the role (only meaningful if alone).
    if others == 0:
        assert (
            c.patch(f"/admin/users/{newbie}", headers=h, json={"role": "admin"}).status_code == 200
        )
        demote_me = c.patch(f"/admin/users/{admin}", headers=h, json={"role": "member"})
        assert demote_me.status_code == 409  # self
        h2 = {"Authorization": f"Bearer {provider.issue(uuid.UUID(newbie)).access_token}"}
        assert (
            c.patch(f"/admin/users/{admin}", headers=h2, json={"role": "member"}).status_code == 200
        )
        last = c.patch(f"/admin/users/{newbie}", headers=h2, json={"disabled": True})
        assert last.status_code == 409

    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE tenants SET allowed_origins = '{}' WHERE id = :t"),
            {"t": CUBEGLE_TENANT_ID},
        )
        conn.execute(text("DELETE FROM groups WHERE id = :g"), {"g": group})
        conn.execute(
            text("DELETE FROM users WHERE id = ANY(CAST(:u AS uuid[]))"),
            {"u": [str(admin), newbie]},
        )
