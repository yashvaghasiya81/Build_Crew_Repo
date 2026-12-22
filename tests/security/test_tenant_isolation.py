"""Tenant isolation (spec 015): an Acme user never reaches Cubegle data, through the API or
directly as the app's database roles, and each layer (app filter, RLS) holds on its own.

To prove the tenant check itself (not just the per-user ACL), the Cubegle rows here are made
"visible" to the Acme user by the ordinary ACL: the Acme user's id is put in a Cubegle
document's `allowed_users`, as a buggy sync or admin action might. Only the tenant check stands
between them.
"""

import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    LocalJWTProvider,
    SqlUserGroupStore,
    User,
)
from rag.api.main import create_app
from rag.assistant import responses
from rag.cache.redis_cache import entry_key, index_key
from rag.retrieval import PgChunkSearch, RetrievalConfig
from rag.shared import CUBEGLE_TENANT_ID, user_session
from rag.sql.catalog import PgCatalogSource
from tests.chat_fakes import BagOfWordsEmbedder
from tests.conftest import CHAT_JWT_SECRET, ChatApp, ChatCorpus, insert_document

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]

ACME_TENANT_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")
CONFIG = RetrievalConfig(top_k=8)
EMBEDDER = BagOfWordsEmbedder()
SECRET_WORD = "zebraquartz"  # appears only in the Cubegle document


class TenantlessSearch(PgChunkSearch):
    """The ACL filter without its tenant check: what the app query was before spec 015."""

    acl_filter = (
        "(CAST(:uid AS uuid) = ANY (c.allowed_users) OR c.allowed_groups && CAST(:gids AS uuid[]))"
    )


@dataclass(frozen=True)
class TwoTenants:
    acme_user: uuid.UUID
    acme_group: uuid.UUID
    cubegle_user: uuid.UUID
    cubegle_group: uuid.UUID
    cubegle_doc: uuid.UUID
    acme_doc: uuid.UUID
    acme_email: str


def _insert_user(conn: Connection, tenant: uuid.UUID, email: str) -> uuid.UUID:
    uid = uuid.uuid4()
    conn.execute(
        text("INSERT INTO users (id, tenant_id, email, password_hash) VALUES (:i, :t, :e, 'x')"),
        {"i": uid, "t": tenant, "e": email},
    )
    return uid


def _insert_group(conn: Connection, tenant: uuid.UUID, name: str) -> uuid.UUID:
    gid = uuid.uuid4()
    conn.execute(
        text("INSERT INTO groups (id, tenant_id, name) VALUES (:i, :t, :n)"),
        {"i": gid, "t": tenant, "n": name},
    )
    return gid


@pytest.fixture
def two_tenants(owner_engine: Engine, clean_ingested: None) -> Iterator[TwoTenants]:
    tag = uuid.uuid4().hex[:8]
    with owner_engine.begin() as conn:
        acme_email = f"erin-{tag}@acme.example"
        acme_user = _insert_user(conn, ACME_TENANT_ID, acme_email)
        acme_group = _insert_group(conn, ACME_TENANT_ID, f"Support-{tag}")
        cubegle_user = _insert_user(conn, CUBEGLE_TENANT_ID, f"cara-{tag}@example.com")
        cubegle_group = _insert_group(conn, CUBEGLE_TENANT_ID, f"HR-{tag}")
        # The Cubegle document names the Acme user in its ACL: only the tenant check blocks it.
        cubegle_doc, _ = insert_document(
            conn,
            "Cubegle secret plan",
            [f"The {SECRET_WORD} launch plan is confidential to Cubegle."],
            [cubegle_user, acme_user],
            [cubegle_group],
            EMBEDDER,
        )
        conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(ACME_TENANT_ID)}
        )
        acme_doc, _ = insert_document(
            conn,
            "Acme handbook",
            ["Acme staff get 18 days of annual leave."],
            [acme_user],
            [],
            EMBEDDER,
        )
    yield TwoTenants(
        acme_user, acme_group, cubegle_user, cubegle_group, cubegle_doc, acme_doc, acme_email
    )
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM users WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": [str(acme_user), str(cubegle_user)]},
        )
        conn.execute(
            text("DELETE FROM groups WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": [str(acme_group), str(cubegle_group)]},
        )


def _acme(t: TwoTenants) -> User:
    return User(t.acme_user, "erin@acme.example", frozenset(), 0, ACME_TENANT_ID)


def _keyword(search: PgChunkSearch, session: Session, user: User, words: str) -> set[uuid.UUID]:
    return {r.document_id for r in search.keyword(session, user, words, 50)}


def test_fixture_documents_carry_their_tenants(
    owner_engine: Engine, two_tenants: TwoTenants
) -> None:
    with owner_engine.connect() as conn:
        rows = dict(
            conn.execute(
                text("SELECT id, tenant_id FROM chunks WHERE document_id IN (:c, :a)").bindparams(
                    c=two_tenants.cubegle_doc, a=two_tenants.acme_doc
                )
            ).all()
        )
    assert set(rows.values()) == {CUBEGLE_TENANT_ID, ACME_TENANT_ID}


# --- Invariant 1: the tenant comes from the user's DB row --------------------------------


@pytest.mark.spec("015", "FR-003")
def test_tenant_comes_from_db_row_not_request(
    owner_engine: Engine, two_tenants: TwoTenants
) -> None:
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    access = AccessService(provider, SqlUserGroupStore(owner_engine))
    token = provider.issue(two_tenants.acme_user).access_token
    assert access.current_user(token).tenant_id == ACME_TENANT_ID

    # A validly signed token that claims the Cubegle tenant changes nothing.
    claims = jwt.decode(token, options={"verify_signature": False})
    forged = jwt.encode(
        {**claims, "tenant_id": str(CUBEGLE_TENANT_ID), "tenant": "cubegle"},
        CHAT_JWT_SECRET,
        algorithm="HS256",
    )
    assert access.current_user(forged).tenant_id == ACME_TENANT_ID

    client = TestClient(create_app(access))
    me = client.get(
        "/auth/me", headers={"Authorization": f"Bearer {forged}"}, params={"tenant": "cubegle"}
    )
    assert me.status_code == 200
    assert me.json()["tenant_id"] == str(ACME_TENANT_ID)


@pytest.mark.spec("015", "FR-004")
def test_suspended_tenant_gets_plain_401(owner_engine: Engine) -> None:
    tid = uuid.uuid4()
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO tenants (id, slug, name, status) "
                "VALUES (:t, :s, 'Suspended Co', 'suspended')"
            ),
            {"t": tid, "s": f"sus-{tid.hex[:8]}"},
        )
        uid = _insert_user(conn, tid, "someone@suspended.example")
    try:
        provider = LocalJWTProvider(
            CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
        )
        client = TestClient(create_app(AccessService(provider, SqlUserGroupStore(owner_engine))))
        suspended = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {provider.issue(uid).access_token}"}
        )
        invalid = client.get("/auth/me", headers={"Authorization": "Bearer not-a-token"})
        assert suspended.status_code == invalid.status_code == 401
        assert suspended.content == invalid.content
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE tenant_id = :t"), {"t": tid})
            conn.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})


# --- Invariant 3: app filter AND RLS, each alone -----------------------------------------


@pytest.mark.spec("015", "FR-005")
def test_rls_alone_blocks_other_tenant_chunks(as_role: AsRole, two_tenants: TwoTenants) -> None:
    acme = _acme(two_tenants)
    with as_role("rag_app", acme.id) as s:
        found = _keyword(TenantlessSearch(CONFIG), s, acme, SECRET_WORD)
        docs = s.execute(text("SELECT id FROM documents")).scalars().all()
    assert two_tenants.cubegle_doc not in found
    assert two_tenants.cubegle_doc not in docs
    # The same role still sees the Acme user's own tenant.
    with as_role("rag_app", acme.id) as s:
        assert two_tenants.acme_doc in _keyword(TenantlessSearch(CONFIG), s, acme, "annual leave")


@pytest.mark.spec("015", "FR-005")
def test_app_filter_alone_blocks_other_tenant_chunks(
    owner_engine: Engine, two_tenants: TwoTenants
) -> None:
    acme = _acme(two_tenants)
    # The owner skips RLS: without the tenant check the Cubegle chunk is reachable ...
    with user_session(owner_engine, acme.id) as s:
        assert two_tenants.cubegle_doc in _keyword(TenantlessSearch(CONFIG), s, acme, SECRET_WORD)
    # ... and the production filter alone keeps it out, in every query it runs.
    search = PgChunkSearch(CONFIG)
    with user_session(owner_engine, acme.id) as s:
        assert two_tenants.cubegle_doc not in _keyword(search, s, acme, SECRET_WORD)
        semantic = search.semantic(s, acme, EMBEDDER.embed([SECRET_WORD])[0], 50)
        assert two_tenants.cubegle_doc not in {r.document_id for r in semantic}
        assert two_tenants.cubegle_doc not in {d.document_id for d in search.documents(s, acme)}
        chunks = search.document_chunks(s, acme, [two_tenants.cubegle_doc], 5)
        assert chunks == []


@pytest.mark.spec("015", "FR-008")
def test_history_rls_checks_tenant(as_role: AsRole, two_tenants: TwoTenants) -> None:
    acme = two_tenants.acme_user
    with as_role("rag_app", acme) as s:
        s.execute(
            text("INSERT INTO chat_conversations (user_id, id, title) VALUES (:u, :c, 'mine')"),
            {"u": acme, "c": uuid.uuid4()},
        )
        tenants = s.execute(text("SELECT DISTINCT tenant_id FROM chat_conversations")).scalars()
        assert set(tenants) == {ACME_TENANT_ID}
    # Writing a row stamped with another tenant is refused.
    with pytest.raises(DBAPIError), as_role("rag_app", acme) as s:
        s.execute(
            text(
                "INSERT INTO chat_conversations (tenant_id, user_id, id, title) "
                "VALUES (:t, :u, :c, 'forged')"
            ),
            {"t": CUBEGLE_TENANT_ID, "u": acme, "c": uuid.uuid4()},
        )


# --- Invariant 4: generated SQL and the catalog stay in the tenant ------------------------


@pytest.mark.spec("015", "FR-006")
def test_sql_rows_and_catalog_stay_in_tenant(
    owner_engine: Engine, as_role: AsRole, two_tenants: TwoTenants
) -> None:
    t = two_tenants
    table = f"tenant_probe_{uuid.uuid4().hex[:6]}"
    with owner_engine.begin() as conn:
        for tenant, user in ((ACME_TENANT_ID, t.acme_user), (CUBEGLE_TENANT_ID, t.cubegle_user)):
            conn.execute(
                text(
                    "INSERT INTO leave_records (tenant_id, user_id, leave_type, start_date, "
                    "end_date, days) VALUES (:t, :u, 'annual', '2026-01-05', '2026-01-06', 2)"
                ),
                {"t": tenant, "u": user},
            )
            conn.execute(
                text(
                    "INSERT INTO table_catalog (tenant_id, table_name, description, columns, "
                    "owner_column) VALUES (:t, :n, :d, '[]', 'user_id')"
                ),
                {"t": tenant, "n": table, "d": f"for {tenant}"},
            )
    try:
        # Generated SQL runs as rag_reader: only the Acme user's own Acme rows.
        with as_role("rag_reader", t.acme_user) as s:
            tenants = set(s.execute(text("SELECT tenant_id FROM leave_records")).scalars())
        assert tenants == {ACME_TENANT_ID}
        # RLS alone: the catalog without any WHERE shows Acme's entries only.
        with as_role("rag_app", t.acme_user) as s:
            descriptions = set(
                s.execute(
                    text("SELECT description FROM table_catalog WHERE table_name = :n"),
                    {"n": table},
                ).scalars()
            )
        assert descriptions == {f"for {ACME_TENANT_ID}"}
        # App filter alone (owner skips RLS).
        catalog = PgCatalogSource(lambda uid: user_session(owner_engine, uid))
        seen = {c.description for c in catalog.tables(_acme(t)) if c.name == table}
        assert seen == {f"for {ACME_TENANT_ID}"}
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM table_catalog WHERE table_name = :n"), {"n": table})
            conn.execute(
                text("DELETE FROM leave_records WHERE user_id IN (:a, :c)"),
                {"a": t.acme_user, "c": t.cubegle_user},
            )


# --- Invariant 2: the cache key carries the tenant ---------------------------------------


@pytest.mark.spec("015", "FR-007")
def test_cache_key_carries_tenant() -> None:
    uid = uuid.uuid4()
    cubegle = User(uid, "x@example.com", frozenset(), 3, CUBEGLE_TENANT_ID)
    acme = User(uid, "x@example.com", frozenset(), 3, ACME_TENANT_ID)
    assert entry_key(cubegle, "e1") != entry_key(acme, "e1")
    assert index_key(cubegle) != index_key(acme)
    assert str(ACME_TENANT_ID) in index_key(acme)
    assert index_key(acme).startswith(f"cacheidx:{ACME_TENANT_ID}:{uid}:3")


# --- Integrity: no membership across tenants ---------------------------------------------


@pytest.mark.spec("015", "FR-009")
def test_cross_tenant_membership_is_refused(owner_engine: Engine, two_tenants: TwoTenants) -> None:
    for tenant in (ACME_TENANT_ID, CUBEGLE_TENANT_ID):
        with pytest.raises(IntegrityError), owner_engine.begin() as conn:
            conn.execute(
                text("INSERT INTO user_groups (tenant_id, user_id, group_id) VALUES (:t, :u, :g)"),
                {"t": tenant, "u": two_tenants.acme_user, "g": two_tenants.cubegle_group},
            )


# --- Ingestion: a sync touches only its own tenant --------------------------------------


@pytest.mark.spec("015", "FR-011")
def test_ingest_role_cannot_write_other_tenant(
    owner_engine: Engine,
    ingest_conn: Connection,
    write_source: Callable[..., object],
    two_tenants: TwoTenants,
) -> None:
    from rag.ingestion.connectors.local import LocalConnector
    from rag.ingestion.service import UnknownTenant, _tenant_id, sync
    from rag.ingestion.sql_store import SqlIngestionStore
    from tests.ingestion_fakes import FakeEmbedder

    with pytest.raises(UnknownTenant):
        _tenant_id(owner_engine, "no-such-tenant")
    with pytest.raises(UnknownTenant):
        _tenant_id(owner_engine, "Bad Slug!")

    root = write_source(
        {"guide.md": "# Acme guide\n\nAcme support hours are 9 to 5."},
        {
            "version": 1,
            "documents": [{"path": "guide.md", "users": [two_tenants.acme_email], "groups": []}],
        },
    )
    store = SqlIngestionStore(ingest_conn, tenant_id=ACME_TENANT_ID)
    # The sync of an Acme folder (where the Cubegle document is "missing") leaves it alone.
    sync(LocalConnector(root), store, FakeEmbedder(), chunk_size=510, overlap=64)
    with owner_engine.connect() as conn:
        still = conn.execute(
            text("SELECT count(*) FROM documents WHERE id = :d"), {"d": two_tenants.cubegle_doc}
        ).scalar_one()
        added = (
            conn.execute(text("SELECT tenant_id FROM documents WHERE source_id = 'guide.md'"))
            .scalars()
            .all()
        )
    assert still == 1
    assert added == [ACME_TENANT_ID]

    # Directly as rag_ingest with Acme's session tenant: Cubegle rows are invisible ...
    with ingest_conn.begin():
        visible = ingest_conn.execute(
            text("SELECT count(*) FROM documents WHERE tenant_id = :t"), {"t": CUBEGLE_TENANT_ID}
        ).scalar_one()
    assert visible == 0
    # ... and a row stamped with Cubegle's tenant is refused.
    with pytest.raises(DBAPIError), ingest_conn.begin():
        ingest_conn.execute(
            text(
                "INSERT INTO documents (tenant_id, source, source_id, title) "
                "VALUES (:t, 'local', 'forged.md', 'forged')"
            ),
            {"t": CUBEGLE_TENANT_ID},
        )


# --- Invariant 6: "no access" looks exactly like "no data" -------------------------------


@pytest.mark.spec("015", "FR-012")
def test_no_access_equals_no_data(
    chat_app: ChatApp, chat_corpus: ChatCorpus, owner_engine: Engine
) -> None:
    u = chat_corpus.users
    with owner_engine.begin() as conn:
        acme = _insert_user(conn, ACME_TENANT_ID, f"tess-{uuid.uuid4().hex[:6]}@acme.example")
        # The Cubegle leave policy names the Acme user: only the tenant check blocks it.
        conn.execute(
            text(
                "UPDATE documents SET allowed_users = allowed_users || CAST(:u AS uuid) WHERE id = :d"
            ),
            {"u": acme, "d": chat_corpus.leave_policy},
        )
        conn.execute(
            text(
                "UPDATE chunks SET allowed_users = allowed_users || CAST(:u AS uuid) "
                "WHERE document_id = :d"
            ),
            {"u": acme, "d": chat_corpus.leave_policy},
        )
    try:
        question = "What is the annual leave policy?"
        assert chat_app.ask(u.alice, question).json()["kind"] == "answer"  # it exists
        cross_tenant = chat_app.ask(acme, question)
        no_data = chat_app.ask(acme, "What is the parking garage schedule?")
        for r in (cross_tenant, no_data):
            assert r.status_code == 200
            assert r.json()["kind"] == "no_answer"
            assert r.json()["answer"] == responses.COULDNT_FIND
        assert cross_tenant.content == no_data.content
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": acme})
