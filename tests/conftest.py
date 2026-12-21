"""Database fixtures shared by integration and security tests.

Set TEST_ADMIN_DATABASE_URL to a superuser URL (e.g. the compose `rag_owner` on the
`postgres` database). The fixtures create a throwaway `rag_test` database, run the
Alembic migrations, and seed two users. Tests that need the database are skipped when
the variable is unset; CI always sets it.

Tests connect as the owner and switch with `SET LOCAL ROLE rag_app` / `rag_reader` /
`rag_ingest`, so row-level security is checked for the real roles without needing their
passwords.

Ingestion (spec 002) DB tests use `ingest_users`, `write_source` and `run_sync`, which
syncs a temporary folder as `rag_ingest` on `ingest_conn` (that also pulls in
`clean_ingested`, so each such test starts with no documents and the 001 seed's documents
are restored afterwards).
"""

import os
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from rag.shared.db import normalize_url, user_session
from tests.ingestion_fakes import FakeEmbedder

TEST_DB = "rag_test"
REPO_ROOT = Path(__file__).resolve().parents[1]
ROLES = {
    "rag_app": "SET LOCAL ROLE rag_app",
    "rag_reader": "SET LOCAL ROLE rag_reader",
    # Ingestion's writer role (spec 002): not a superuser, so RLS and grants apply to it.
    "rag_ingest": "SET LOCAL ROLE rag_ingest",
}


@dataclass(frozen=True)
class Seed:
    alice: uuid.UUID
    bob: uuid.UUID
    hr_group: uuid.UUID
    alice_doc: uuid.UUID
    bob_doc: uuid.UUID
    hr_doc: uuid.UUID


def _insert_seed_documents(conn: Connection, s: Seed) -> None:
    """The 001 seed's three documents, one chunk each (also used to restore them)."""
    docs = [
        (s.alice_doc, "alice-private", [s.alice], []),
        (s.bob_doc, "bob-private", [s.bob], []),
        (s.hr_doc, "hr-policy", [], [s.hr_group]),
    ]
    for doc_id, title, users, groups in docs:
        params = {"id": doc_id, "t": title, "u": users, "g": groups}
        conn.execute(
            text(
                "INSERT INTO documents (id, source, source_id, title, "
                "allowed_users, allowed_groups) "
                "VALUES (:id, 'local', :t, :t, CAST(:u AS uuid[]), CAST(:g AS uuid[]))"
            ),
            params,
        )
        conn.execute(
            text(
                "INSERT INTO chunks (document_id, ordinal, text, "
                "allowed_users, allowed_groups) "
                "VALUES (:id, 0, :t, CAST(:u AS uuid[]), CAST(:g AS uuid[]))"
            ),
            params,
        )


@pytest.fixture(scope="session")
def owner_engine() -> Iterator[Engine]:
    admin_url = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if not admin_url:
        if os.environ.get("CI"):
            pytest.fail("TEST_ADMIN_DATABASE_URL must be set in CI; DB tests may not skip")
        pytest.skip("TEST_ADMIN_DATABASE_URL not set")

    admin = create_engine(normalize_url(admin_url), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {TEST_DB}"))
    admin.dispose()

    test_url = make_url(normalize_url(admin_url)).set(database=TEST_DB)
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option(
        "sqlalchemy.url", test_url.render_as_string(hide_password=False).replace("%", "%%")
    )
    command.upgrade(cfg, "head")

    engine = create_engine(test_url)
    yield engine
    engine.dispose()

    # Leave nothing behind: drop the throwaway test DB at the end of the run as well.
    admin = create_engine(normalize_url(admin_url), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture(scope="session")
def seed(owner_engine: Engine) -> Seed:
    s = Seed(*(uuid.uuid4() for _ in range(6)))
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash) VALUES "
                "(:a, 'alice@example.com', 'x'), (:b, 'bob@example.com', 'x')"
            ),
            {"a": s.alice, "b": s.bob},
        )
        conn.execute(text("INSERT INTO groups (id, name) VALUES (:g, 'hr')"), {"g": s.hr_group})
        conn.execute(
            text("INSERT INTO user_groups (user_id, group_id) VALUES (:a, :g)"),
            {"a": s.alice, "g": s.hr_group},
        )
        _insert_seed_documents(conn, s)
        conn.execute(
            text(
                "INSERT INTO leave_records (user_id, leave_type, start_date, end_date, days) "
                "VALUES (:a, 'annual', '2026-03-02', '2026-03-03', 2), "
                "(:b, 'sick', '2026-04-06', '2026-04-06', 1)"
            ),
            {"a": s.alice, "b": s.bob},
        )
    return s


@pytest.fixture
def as_role(owner_engine: Engine) -> object:
    """`with as_role("rag_app", user_id) as session:` runs as that role and user."""

    @contextmanager
    def _as_role(role: str, user_id: uuid.UUID | None) -> Iterator[Session]:
        if user_id is None:
            with Session(owner_engine) as session, session.begin():
                session.execute(text(ROLES[role]))
                yield session
            return
        with user_session(owner_engine, user_id) as session:
            session.execute(text(ROLES[role]))
            yield session

    return _as_role


# --- Ingestion (spec 002) ---------------------------------------------------------------
#
# DB ingestion tests run `sync()` as `rag_ingest` (RLS and grants apply) against a
# temporary source folder. They use their own users and groups (`ingest_users`), never the
# 001 `seed` principals, and `clean_ingested` gives each test an empty document set.

MANIFEST_NAME = "_access.yaml"


@dataclass(frozen=True)
class IngestUsers:
    """Principals for ingestion DB tests. Memberships: Alice -> HR, Bob -> Sales,
    Carol -> HR + Sales, Dave -> none."""

    alice: uuid.UUID
    bob: uuid.UUID
    carol: uuid.UUID
    dave: uuid.UUID
    hr: uuid.UUID
    sales: uuid.UUID
    alice_email: str = "ingest-alice@example.com"
    bob_email: str = "ingest-bob@example.com"
    carol_email: str = "ingest-carol@example.com"
    dave_email: str = "ingest-dave@example.com"
    hr_name: str = "HR"
    sales_name: str = "Sales"


@pytest.fixture(scope="session")
def ingest_users(owner_engine: Engine) -> IngestUsers:
    u = IngestUsers(*(uuid.uuid4() for _ in range(6)))
    users = [
        (u.alice, u.alice_email),
        (u.bob, u.bob_email),
        (u.carol, u.carol_email),
        (u.dave, u.dave_email),
    ]
    memberships = [(u.alice, u.hr), (u.bob, u.sales), (u.carol, u.hr), (u.carol, u.sales)]
    with owner_engine.begin() as conn:
        for user_id, email in users:
            conn.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:id, :e, 'x')"),
                {"id": user_id, "e": email},
            )
        for group_id, name in ((u.hr, u.hr_name), (u.sales, u.sales_name)):
            conn.execute(
                text("INSERT INTO groups (id, name) VALUES (:id, :n)"), {"id": group_id, "n": name}
            )
        for user_id, group_id in memberships:
            conn.execute(
                text("INSERT INTO user_groups (user_id, group_id) VALUES (:u, :g)"),
                {"u": user_id, "g": group_id},
            )
    return u


def _wipe_ingested(conn: Connection) -> None:
    # Every document goes (chunks cascade), including the 001 seed's, which the caller
    # restores: sync stores documents with source='local' like the seed, so a sync of a
    # temporary folder would otherwise see the seed as deleted files and remove them.
    conn.execute(text("DELETE FROM documents"))
    # The 001 seed's leave rows have no source_id; only ingested rows have one.
    conn.execute(text("DELETE FROM leave_records WHERE source_id IS NOT NULL"))
    conn.execute(text("DELETE FROM table_sources"))
    conn.execute(text("DELETE FROM table_catalog"))


@pytest.fixture
def clean_ingested(owner_engine: Engine, seed: Seed) -> Iterator[None]:
    """Empty documents/chunks, ingested leave rows, `table_sources` and `table_catalog`
    before and after the test. The 001 seed's documents are absent during the test and
    restored afterwards with the same ids; its users, groups and leave rows are untouched."""
    with owner_engine.begin() as conn:
        _wipe_ingested(conn)
    try:
        yield
    finally:
        with owner_engine.begin() as conn:
            _wipe_ingested(conn)
            _insert_seed_documents(conn, seed)


@pytest.fixture
def ingest_conn(owner_engine: Engine, clean_ingested: None) -> Iterator[Connection]:
    """An owner connection switched (session-level) to `rag_ingest`, outside any transaction,
    for `SqlIngestionStore`. Depends on `clean_ingested` so it is closed before the cleanup
    runs (no lock of an open sync transaction can block the owner's DELETEs)."""
    conn = owner_engine.connect()
    try:
        conn.execute(text("SET ROLE rag_ingest"))
        conn.commit()
        yield conn
    finally:
        try:
            if conn.in_transaction():
                conn.rollback()
            conn.execute(text("RESET ROLE"))
            conn.execute(text("SELECT pg_advisory_unlock_all()"))
            conn.commit()
        finally:
            # Never hand a connection with a role or a session lock back to the pool.
            conn.invalidate()
            conn.close()


@pytest.fixture
def source_dir(tmp_path: Path) -> Path:
    """An empty source root for one test."""
    root = tmp_path / "source"
    root.mkdir()
    return root


WriteSource = Callable[[Mapping[str, bytes | str], Mapping[str, Any] | str | None], Path]


@pytest.fixture
def write_source(source_dir: Path) -> WriteSource:
    """`write_source(files, manifest) -> root` writes `files` (relative POSIX path -> bytes
    or UTF-8 text, newlines kept as given) under `source_dir`, then the manifest
    `_access.yaml`: a dict is YAML-dumped, a str is written raw (for malformed YAML), and
    None means no manifest (an existing one is removed). Call again to change the folder
    between syncs; delete files with `(root / path).unlink()`."""

    def _write(files: Mapping[str, bytes | str], manifest: Mapping[str, Any] | str | None) -> Path:
        for rel, content in files.items():
            path = source_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        manifest_path = source_dir / MANIFEST_NAME
        if manifest is None:
            manifest_path.unlink(missing_ok=True)
        elif isinstance(manifest, str):
            manifest_path.write_bytes(manifest.encode("utf-8"))
        else:
            dumped = yaml.safe_dump(dict(manifest), sort_keys=False, allow_unicode=True)
            manifest_path.write_bytes(dumped.encode("utf-8"))
        return source_dir

    return _write


@pytest.fixture
def run_sync(ingest_conn: Connection) -> Callable[..., Any]:
    """`run_sync(root, *, embedder=None, chunk_size=510, overlap=64) -> SyncReport`: one
    sync of `root` through `LocalConnector` and `SqlIngestionStore(ingest_conn)` as
    `rag_ingest`, with a `FakeEmbedder` unless one is given. `SyncRefused` propagates."""

    def _run(
        root: Path,
        *,
        embedder: Any = None,
        chunk_size: int = 510,
        overlap: int = 64,
    ) -> Any:
        # Imported here: until the modules exist, only the tests that sync fail.
        from rag.ingestion.connectors.local import LocalConnector
        from rag.ingestion.service import sync
        from rag.ingestion.sql_store import SqlIngestionStore

        return sync(
            LocalConnector(root),
            SqlIngestionStore(ingest_conn),
            embedder if embedder is not None else FakeEmbedder(),
            chunk_size=chunk_size,
            overlap=overlap,
        )

    return _run


@pytest.fixture
def acl_version(owner_engine: Engine) -> Callable[[uuid.UUID], int]:
    """`acl_version(user_id) -> int`, read as the owner (bypasses RLS)."""

    def _read(user_id: uuid.UUID) -> int:
        with owner_engine.connect() as conn:
            return int(
                conn.execute(
                    text("SELECT acl_version FROM users WHERE id = :id"), {"id": user_id}
                ).scalar_one()
            )

    return _read


# --- Document route (spec 003) ----------------------------------------------------------
#
# `chat_corpus` stores a small document set for the `ingest_users` principals, with
# `BagOfWordsEmbedder` vectors, as the owner (no sync needed). It pulls in `clean_ingested`,
# so each test starts from no documents and the 001 seed documents are restored afterwards.


def insert_document(
    conn: Connection,
    title: str,
    texts: Sequence[str],
    users: Sequence[uuid.UUID],
    groups: Sequence[uuid.UUID],
    embedder: Any,
    *,
    source_id: str | None = None,
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """Insert one document and its chunks (ACL copied onto every chunk); return their ids."""
    doc_id = uuid.uuid4()
    acl = {"u": list(users), "g": list(groups)}
    conn.execute(
        text(
            "INSERT INTO documents (id, source, source_id, title, allowed_users, allowed_groups) "
            "VALUES (:id, 'chat-test', :sid, :t, CAST(:u AS uuid[]), CAST(:g AS uuid[]))"
        ),
        {"id": doc_id, "sid": source_id or f"{title}-{doc_id}", "t": title, **acl},
    )
    chunk_ids = [uuid.uuid4() for _ in texts]
    vectors = embedder.embed(list(texts))
    conn.execute(
        text(
            "INSERT INTO chunks (id, document_id, ordinal, text, embedding, "
            "allowed_users, allowed_groups) VALUES (:cid, :id, :o, :x, CAST(:e AS vector), "
            "CAST(:u AS uuid[]), CAST(:g AS uuid[]))"
        ),
        [
            {
                "cid": cid,
                "id": doc_id,
                "o": i,
                "x": body,
                "e": "[" + ",".join(f"{v:.6f}" for v in vec) + "]",
                **acl,
            }
            for i, (cid, body, vec) in enumerate(zip(chunk_ids, texts, vectors, strict=True))
        ],
    )
    return doc_id, chunk_ids


@dataclass(frozen=True)
class ChatCorpus:
    users: IngestUsers
    leave_policy: uuid.UUID  # HR group
    sales_playbook: uuid.UUID  # Sales group
    private: Mapping[uuid.UUID, uuid.UUID]  # user id -> that user's private document
    canaries: Mapping[uuid.UUID, str]  # user id -> that user's canary


@pytest.fixture
def chat_corpus(
    owner_engine: Engine, ingest_users: IngestUsers, clean_ingested: None
) -> ChatCorpus:
    from tests.chat_fakes import BagOfWordsEmbedder

    u = ingest_users
    emb = BagOfWordsEmbedder()
    names = {u.alice: "alice", u.bob: "bob", u.carol: "carol", u.dave: "dave"}
    canaries = {uid: f"CANARY-{name.upper()}-{uuid.uuid4().hex[:8]}" for uid, name in names.items()}
    with owner_engine.begin() as conn:
        leave, _ = insert_document(
            conn,
            "Leave policy",
            [
                "Annual leave policy: every employee gets 20 days of annual leave per year.",
                "Unused annual leave carries over to the next year, up to 5 days.",
            ],
            [],
            [u.hr],
            emb,
        )
        sales, _ = insert_document(
            conn,
            "Sales playbook",
            ["Sales playbook: quarterly targets and discount approval rules for deals."],
            [],
            [u.sales],
            emb,
        )
        private = {}
        for uid, name in names.items():
            private[uid], _ = insert_document(
                conn,
                f"{name.title()} private notes",
                [f"Private notes of {name.title()}. Personal reference code {canaries[uid]}."],
                [uid],
                [],
                emb,
            )
    return ChatCorpus(u, leave, sales, private, canaries)


CHAT_JWT_SECRET = "chat-test-secret-0123456789abcdef-0123456789"


@dataclass
class ChatApp:
    """A `/chat` test client over the real retrieval and DB-backed identity, with fake
    guardrails, intent and answer model. `token(user_id)` issues a valid bearer token."""

    client: Any
    provider: Any
    assistant: Any
    steps: dict[str, Any]
    history: Any = None  # spec 014: the saved chat history, in Postgres as rag_app

    def token(self, user_id: uuid.UUID) -> str:
        return str(self.provider.issue(user_id).access_token)

    def ask(self, asker: uuid.UUID, question: str, **body: Any) -> Any:
        return self.client.post(
            "/chat",
            json={"question": question, **body},
            headers={"Authorization": f"Bearer {self.token(asker)}"},
        )


@pytest.fixture
def chat_app(owner_engine: Engine, chat_corpus: ChatCorpus, as_role: Any) -> ChatApp:
    from fastapi.testclient import TestClient

    from rag.access import (
        AccessService,
        InMemoryRevocationStore,
        LocalJWTProvider,
        SqlUserGroupStore,
    )
    from rag.api.main import create_app
    from rag.assistant import ChatAssistant
    from rag.history import ChatHistory, SqlHistoryStore
    from rag.retrieval import PgChunkSearch, RetrievalConfig, Retriever
    from tests.chat_fakes import BagOfWordsEmbedder, fake_steps

    @contextmanager
    def sessions(user_id: uuid.UUID) -> Iterator[Session]:
        with as_role("rag_app", user_id) as s:
            yield s

    config = RetrievalConfig(top_k=8)
    retriever = Retriever(sessions, PgChunkSearch(config), BagOfWordsEmbedder(), config)
    steps = fake_steps(retriever=retriever)
    assistant = ChatAssistant(**steps)
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    access = AccessService(provider, SqlUserGroupStore(owner_engine))
    history = ChatHistory(SqlHistoryStore(sessions))
    client = TestClient(create_app(access, assistant=assistant, history=history))
    return ChatApp(client, provider, assistant, steps, history)
