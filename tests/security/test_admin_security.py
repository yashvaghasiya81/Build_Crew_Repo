"""Admin panel security (spec 017): only admins, only their own tenant, access changes refresh.

The role is read from the database for every request (invariant 1); every admin query runs as
`rag_admin`, whose row policies AND the app's tenant filter keep an admin inside their tenant
(invariant 3, both layers); an id from another tenant is answered exactly like an unknown id
(invariant 6); membership and document changes bump `acl_version` (invariant 2).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text

from rag.access import AccessService, InMemoryRevocationStore, LocalJWTProvider, SqlUserGroupStore
from rag.admin import AdminService, SqlAdminStore
from rag.api.main import create_app
from rag.shared import CUBEGLE_TENANT_ID
from tests.conftest import CHAT_JWT_SECRET

ACME = uuid.UUID("00000000-0000-0000-0000-000000000002")


@dataclass(frozen=True)
class World:
    client: TestClient
    provider: LocalJWTProvider
    cubegle_admin: uuid.UUID
    cubegle_member: uuid.UUID
    cubegle_group: uuid.UUID
    cubegle_doc: uuid.UUID
    acme_admin: uuid.UUID
    acme_group: uuid.UUID

    def auth(self, user: uuid.UUID) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.provider.issue(user).access_token}"}


def _user(conn: Connection, tenant: uuid.UUID, email: str, role: str = "member") -> uuid.UUID:
    return uuid.UUID(
        str(
            conn.execute(
                text(
                    "INSERT INTO users (tenant_id, email, password_hash, role) "
                    "VALUES (:t, :e, 'x', :r) RETURNING id"
                ),
                {"t": tenant, "e": email, "r": role},
            ).scalar_one()
        )
    )


def _group(conn: Connection, tenant: uuid.UUID, name: str) -> uuid.UUID:
    return uuid.UUID(
        str(
            conn.execute(
                text("INSERT INTO groups (tenant_id, name) VALUES (:t, :n) RETURNING id"),
                {"t": tenant, "n": name},
            ).scalar_one()
        )
    )


@pytest.fixture
def world(owner_engine: Engine) -> Iterator[World]:
    tag = uuid.uuid4().hex[:8]
    with owner_engine.begin() as conn:
        c_admin = _user(conn, CUBEGLE_TENANT_ID, f"boss-{tag}@example.com", "admin")
        c_member = _user(conn, CUBEGLE_TENANT_ID, f"pat-{tag}@example.com")
        c_group = _group(conn, CUBEGLE_TENANT_ID, f"HR-{tag}")
        conn.execute(
            text("INSERT INTO user_groups (tenant_id, user_id, group_id) VALUES (:t, :u, :g)"),
            {"t": CUBEGLE_TENANT_ID, "u": c_member, "g": c_group},
        )
        c_doc = uuid.UUID(
            str(
                conn.execute(
                    text(
                        "INSERT INTO documents (tenant_id, source, source_id, title, "
                        "allowed_users, allowed_groups) VALUES (:t, 'upload', :sid, 'Pay bands', "
                        "CAST(:u AS uuid[]), CAST(:g AS uuid[])) RETURNING id"
                    ),
                    {
                        "t": CUBEGLE_TENANT_ID,
                        "sid": f"uploads/pay-{tag}.md",
                        "u": [str(c_member)],
                        "g": [str(c_group)],
                    },
                ).scalar_one()
            )
        )
        conn.execute(
            text(
                "INSERT INTO chunks (tenant_id, document_id, ordinal, text, allowed_users, "
                "allowed_groups) SELECT tenant_id, id, 0, 'secret pay bands', allowed_users, "
                "allowed_groups FROM documents WHERE id = :d"
            ),
            {"d": c_doc},
        )
        a_admin = _user(conn, ACME, f"erin-{tag}@acme.example", "admin")
        a_group = _group(conn, ACME, f"Support-{tag}")
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    app = create_app(
        AccessService(provider, SqlUserGroupStore(owner_engine)),
        admin_service=AdminService(SqlAdminStore(owner_engine)),
        password_login=True,
    )
    yield World(TestClient(app), provider, c_admin, c_member, c_group, c_doc, a_admin, a_group)
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM documents WHERE id = :d"), {"d": c_doc})
        conn.execute(
            text("DELETE FROM users WHERE id = ANY(CAST(:u AS uuid[]))"),
            {"u": [str(x) for x in (c_admin, c_member, a_admin)]},
        )
        conn.execute(
            text("DELETE FROM groups WHERE id = ANY(CAST(:g AS uuid[]))"),
            {"g": [str(c_group), str(a_group)]},
        )


def _acl(engine: Engine, user: uuid.UUID) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text("SELECT acl_version FROM users WHERE id = :u"), {"u": user}
            ).scalar_one()
        )


def _snapshot(engine: Engine) -> tuple[Any, ...]:
    with engine.connect() as conn:
        return tuple(
            conn.execute(text(q)).scalar_one()
            for q in (
                "SELECT count(*) FROM users",
                "SELECT string_agg(id::text || role || disabled::text || acl_version, ',' ORDER BY id) FROM users",
                "SELECT count(*) FROM groups",
                "SELECT count(*) FROM user_groups",
                "SELECT count(*) FROM documents",
                "SELECT count(*) FROM document_uploads",
                "SELECT string_agg(array_to_string(allowed_origins, ' ') || widget_title, ',' ORDER BY id) FROM tenants",
            )
        )


def _admin_calls() -> list[tuple[str, str]]:
    """Every /admin route the API serves, from its own route table (OpenAPI)."""
    paths = create_app(password_login=True).openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, ops in paths.items()
        if path.startswith("/admin")
        for method in ops
    )


def _call(
    client: TestClient, method: str, path: str, headers: dict[str, str], ids: dict[str, str]
) -> int:
    url = path.format(**ids)
    if method == "POST" and path == "/admin/documents":
        return client.post(
            url,
            headers=headers,
            files={"file": ("x.md", b"hello", "text/markdown")},
            data={"users": ids["user_id"]},
        ).status_code
    body = {
        "/admin/users": {"email": f"new-{uuid.uuid4().hex[:6]}@example.com", "role": "admin"},
        "/admin/users/{user_id}": {"role": "admin", "disabled": True},
        "/admin/groups": {"name": f"g-{uuid.uuid4().hex[:6]}"},
        "/admin/widget": {
            "allowed_origins": ["https://evil.example"],
            "title": "x",
            "color": "#000000",
        },
    }.get(path)
    return client.request(method, url, headers=headers, json=body).status_code


@pytest.mark.spec("017", "FR-001")
def test_role_comes_from_db_not_claims(world: World, owner_engine: Engine) -> None:
    """A token that claims admin gives nothing; promoting in the DB takes effect at once."""
    real = world.provider.issue(world.cubegle_member).access_token
    claims = jwt.decode(real, CHAT_JWT_SECRET, algorithms=["HS256"])
    forged = jwt.encode(
        {**claims, "role": "admin", "is_admin": True}, CHAT_JWT_SECRET, algorithm="HS256"
    )
    assert (
        world.client.get("/admin/users", headers={"Authorization": f"Bearer {forged}"}).status_code
        == 403
    )
    me = world.client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).json()
    assert me["role"] == "member"

    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE users SET role = 'admin' WHERE id = :u"), {"u": world.cubegle_member}
        )
    assert (
        world.client.get("/admin/users", headers={"Authorization": f"Bearer {real}"}).status_code
        == 200
    )
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE users SET role = 'member', disabled = true WHERE id = :u"),
            {"u": world.cubegle_member},
        )
    # Disabled: refused like a signed-out user on every route.
    assert (
        world.client.get("/auth/me", headers={"Authorization": f"Bearer {real}"}).status_code == 401
    )


@pytest.mark.spec("017", "FR-002")
def test_member_gets_403_everywhere(world: World, owner_engine: Engine) -> None:
    calls = _admin_calls()
    assert len(calls) >= 13, calls
    ids = {
        "user_id": str(world.cubegle_member),
        "group_id": str(world.cubegle_group),
        "item_id": str(world.cubegle_doc),
    }
    before = _snapshot(owner_engine)
    member = world.auth(world.cubegle_member)
    for method, path in calls:
        assert _call(world.client, method, path, member, ids) == 403, (method, path)
        assert _call(world.client, method, path, {}, ids) == 401, (method, path)
    assert _snapshot(owner_engine) == before


@pytest.mark.spec("017", "FR-003", "FR-008")
def test_acme_admin_cannot_touch_cubegle(world: World, owner_engine: Engine) -> None:
    c, h = world.client, world.auth(world.acme_admin)
    listed = str(
        [c.get(p, headers=h).json() for p in ("/admin/users", "/admin/groups", "/admin/documents")]
    )
    for cubegle_id in (
        world.cubegle_admin,
        world.cubegle_member,
        world.cubegle_group,
        world.cubegle_doc,
    ):
        assert str(cubegle_id) not in listed
    assert str(world.acme_admin) in listed and str(world.acme_group) in listed

    unknown = c.patch(f"/admin/users/{uuid.uuid4()}", headers=h, json={"disabled": True})
    before = _snapshot(owner_engine)
    foreign = [
        c.patch(f"/admin/users/{world.cubegle_member}", headers=h, json={"disabled": True}),
        c.delete(f"/admin/groups/{world.cubegle_group}", headers=h),
        c.put(f"/admin/groups/{world.acme_group}/members/{world.cubegle_member}", headers=h),
        c.put(f"/admin/groups/{world.cubegle_group}/members/{world.acme_admin}", headers=h),
        c.delete(f"/admin/groups/{world.cubegle_group}/members/{world.cubegle_member}", headers=h),
        c.delete(f"/admin/documents/{world.cubegle_doc}", headers=h),
        c.post(
            "/admin/documents",
            headers=h,
            files={"file": ("leak.md", b"x", "text/markdown")},
            data={"users": str(world.cubegle_member)},
        ),
    ]
    for r in foreign:
        assert (
            (r.status_code, r.content)
            == (unknown.status_code, unknown.content)
            == (404, unknown.content)
        )
    assert _snapshot(owner_engine) == before

    # The database layer alone (no app filter): as rag_admin for the Acme admin, Cubegle rows
    # are invisible and cannot be changed.
    with owner_engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(world.acme_admin)}
        )
        conn.execute(text("SET LOCAL ROLE rag_admin"))
        for table in ("users", "groups", "user_groups", "documents"):
            seen = conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE tenant_id <> :t"), {"t": ACME}
            ).scalar_one()
            assert seen == 0, table
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 1
        assert (
            conn.execute(
                text("DELETE FROM documents WHERE id = :d"), {"d": world.cubegle_doc}
            ).rowcount
            == 0
        )
        assert (
            conn.execute(
                text("UPDATE users SET role = 'admin' WHERE id = :u"), {"u": world.cubegle_member}
            ).rowcount
            == 0
        )
        assert (
            conn.execute(
                text("UPDATE tenants SET widget_title = 'pwned' WHERE id = :t"),
                {"t": CUBEGLE_TENANT_ID},
            ).rowcount
            == 0
        )
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM documents WHERE id = :d"), {"d": world.cubegle_doc}
            ).scalar_one()
            == 1
        )


@pytest.mark.spec("017", "FR-005")
def test_membership_change_bumps_acl_version(world: World, owner_engine: Engine) -> None:
    c, h, m = world.client, world.auth(world.cubegle_admin), world.cubegle_member
    v0 = _acl(owner_engine, m)
    new_group = c.post(
        "/admin/groups", headers=h, json={"name": f"Finance-{uuid.uuid4().hex[:6]}"}
    ).json()["id"]
    assert c.put(f"/admin/groups/{new_group}/members/{m}", headers=h).status_code == 204
    assert _acl(owner_engine, m) == v0 + 1
    assert (
        c.put(f"/admin/groups/{new_group}/members/{m}", headers=h).status_code == 204
    )  # no change
    assert _acl(owner_engine, m) == v0 + 1
    assert c.delete(f"/admin/groups/{new_group}/members/{m}", headers=h).status_code == 204
    assert _acl(owner_engine, m) == v0 + 2
    assert c.put(f"/admin/groups/{new_group}/members/{m}", headers=h).status_code == 204
    assert c.delete(f"/admin/groups/{new_group}", headers=h).status_code == 204
    assert _acl(owner_engine, m) == v0 + 4
    # Deleting an uploaded document: its readers' access refreshes and its chunks are gone.
    assert c.delete(f"/admin/documents/{world.cubegle_doc}", headers=h).status_code == 204
    assert _acl(owner_engine, m) == v0 + 5
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM chunks WHERE document_id = :d"), {"d": world.cubegle_doc}
            ).scalar_one()
            == 0
        )


@pytest.mark.spec("023", "FR-002", "FR-003", "FR-004")
def test_dashboard_counts_only_the_admins_own_company(world: World, owner_engine: Engine) -> None:
    """Rows of another company change nothing; a member is refused; no person, question or SQL."""
    boss, erin = world.auth(world.cubegle_admin), world.auth(world.acme_admin)
    before = world.client.get("/admin/dashboard", headers=boss).json()
    acme_before = world.client.get("/admin/dashboard", headers=erin).json()
    with owner_engine.begin() as conn:
        for outcome, ms in (("answer", 3000), ("answer", 5000), ("error", 90000)):
            conn.execute(
                text(
                    "INSERT INTO audit_log (tenant_id, request_id, user_id, route, outcome, "
                    "latency_ms, sql_text) VALUES (:t, gen_random_uuid(), :u, 'sql', :o, :ms, "
                    "'SELECT secret_marker')"
                ),
                {"t": ACME, "u": world.acme_admin, "o": outcome, "ms": ms},
            )
    assert world.client.get("/admin/dashboard", headers=boss).json() == before
    reply = world.client.get("/admin/dashboard", headers=erin)
    acme = reply.json()
    assert acme["questions"] == acme_before["questions"] + 3
    assert acme["records"] == acme_before["records"] + 2
    assert acme["failed"] == acme_before["failed"] + 1
    if not acme_before["questions"]:
        assert (acme["people"], acme["average_ms"]) == (1, 4000)  # the failed one is left out
    for hidden in ("secret_marker", str(world.acme_admin), "@"):
        assert hidden not in reply.text
    member = world.auth(world.cubegle_member)
    assert world.client.get("/admin/dashboard", headers=member).status_code == 403
    assert world.client.get("/admin/dashboard").status_code == 401
    with owner_engine.connect() as conn:  # the admin role still cannot read what was asked
        for column, allowed in (("latency_ms", True), ("sql_text", False), ("chunk_ids", False)):
            sql = text("SELECT has_column_privilege('rag_admin', 'rag.audit_log', :c, 'SELECT')")
            assert conn.execute(sql, {"c": column}).scalar_one() is allowed
    # A company named in the request is ignored: the company comes from the signed-in admin.
    asked = world.client.get(f"/admin/dashboard?tenant_id={ACME}&tenant=acme", headers=boss)
    assert asked.json() == before
    assert world.client.get("/admin/dashboard?days=0", headers=boss).status_code == 422
