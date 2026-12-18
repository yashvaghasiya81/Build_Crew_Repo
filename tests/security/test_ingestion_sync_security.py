"""Deletions and access changes reach the chunks and invalidate caches (spec 002, User Story 3).

FR-030 - FR-035, FR-040, FR-057, FR-060, FR-061, plus the two-connection membership race from
the plan (a group-membership writer and a sync share `SYNC_LOCK_KEY`, so they never overlap).

Every test first syncs the same small folder as `rag_ingest` (`run_sync`, fake embedder,
8-token chunks so each document has several chunks):

    private/alice.md      users [Alice]       (read by Alice)
    private/bob.md        users [Bob]         (read by Bob)
    private/dave.md       users [Dave]        (read by Dave)
    hr/leave-policy.txt   groups [HR]         (read by Alice and Carol)

Memberships (`ingest_users`): Alice -> HR, Bob -> Sales, Carol -> HR + Sales, Dave -> none.

It then edits the folder or the manifest and syncs again. Checks are made three ways: the
stored rows as the owner (RLS bypassed), what each user and no user at all can read as
`rag_app` through RLS, and every user's `acl_version` (exact deltas: an affected user rises by
exactly 1 per committed document change, every other user by 0). After every sync,
`_assert_chunk_acls_match_documents` checks that no chunk's access lists differ from its
document's.

Failures "partway" (FR-035, FR-060) are injected inside the sync's own transaction with a
temporary BEFORE ROW trigger (created as the owner, dropped before cleanup) that raises on
some rows of one document's chunks or on one user's `acl_version` update, so the test does
not depend on how the store orders its statements.
"""

import uuid
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session

from rag.ingestion.base import SYNC_LOCK_KEY, Issue, SkipReason, SyncRefused
from tests.conftest import IngestUsers, WriteSource
from tests.ingestion_fakes import FakeEmbedder

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]
RunSync = Callable[..., Any]
# path -> (allowed user emails, allowed group names), i.e. the manifest's document entries.
Acl = dict[str, tuple[list[str], list[str]]]

# One FakeEmbedder token per word: 40-word files give several 8-token chunks per document.
SMALL_CHUNKS: dict[str, int] = {"chunk_size": 8, "overlap": 2}

ALICE_DOC = "private/alice.md"
BOB_DOC = "private/bob.md"
DAVE_DOC = "private/dave.md"
HR_DOC = "hr/leave-policy.txt"
TAGS = {ALICE_DOC: "alicedoc", BOB_DOC: "bobdoc", DAVE_DOC: "davedoc", HR_DOC: "hrdoc"}

# --- folder and manifest helpers ----------------------------------------------------------


def _body(tag: str, words: int = 40) -> str:
    """Synthetic text of `words` distinct words, e.g. `hrdoc0 hrdoc1 ...`."""
    return " ".join(f"{tag}{i}" for i in range(words)) + "\n"


def _initial_acl(u: IngestUsers) -> Acl:
    return {
        ALICE_DOC: ([u.alice_email], []),
        BOB_DOC: ([u.bob_email], []),
        DAVE_DOC: ([u.dave_email], []),
        HR_DOC: ([], [u.hr_name]),
    }


def _write(
    write_source: WriteSource, acl: Acl, files: Mapping[str, bytes | str] | None = None
) -> Path:
    """Write `files` (if any) and a manifest listing exactly the entries in `acl`."""
    documents = [
        {"path": path, "users": list(users), "groups": list(groups)}
        for path, (users, groups) in acl.items()
    ]
    return write_source(dict(files or {}), {"version": 1, "documents": documents})


def _delete(root: Path, acl: Acl, path: str) -> None:
    """Delete a source file and its manifest entry (write the manifest afterwards)."""
    (root / path).unlink()
    del acl[path]


def _ids(u: IngestUsers) -> dict[str, uuid.UUID]:
    return {"alice": u.alice, "bob": u.bob, "carol": u.carol, "dave": u.dave}


def _people(u: IngestUsers) -> dict[str, uuid.UUID | None]:
    """Every ingest user, plus a request with no user at all."""
    return {**_ids(u), "nobody": None}


def _readers(u: IngestUsers, users: Sequence[str], groups: Sequence[str]) -> set[str]:
    """Names of the ingest users a manifest entry lets read the document."""
    by_email = {u.alice_email: "alice", u.bob_email: "bob", u.carol_email: "carol"}
    by_email[u.dave_email] = "dave"
    members = {u.hr_name: {"alice", "carol"}, u.sales_name: {"bob", "carol"}}
    names = {by_email[e] for e in users}
    for g in groups:
        names |= members[g]
    return names


def _readers_by_id(
    u: IngestUsers, users: Sequence[uuid.UUID], groups: Sequence[uuid.UUID]
) -> set[uuid.UUID]:
    """Ids of the users stored access arrays let read a document (memberships as seeded)."""
    members = {u.hr: {u.alice, u.carol}, u.sales: {u.bob, u.carol}}
    ids = set(users)
    for g in groups:
        ids |= members.get(g, set())
    return ids


# --- database helpers ---------------------------------------------------------------------


def _assert_chunk_acls_match_documents(engine: Engine) -> None:
    """The invariant checked after every sync: 0 chunks whose allowed_users/allowed_groups
    differ from their document's (and no chunk without a document)."""
    with engine.connect() as conn:
        drifted = conn.execute(
            text(
                "SELECT coalesce(d.source_id, '<no document>') AS source_id, c.ordinal "
                "FROM chunks c LEFT JOIN documents d ON d.id = c.document_id "
                "WHERE d.id IS NULL "
                "OR c.allowed_users IS DISTINCT FROM d.allowed_users "
                "OR c.allowed_groups IS DISTINCT FROM d.allowed_groups"
            )
        ).all()
    assert drifted == [], f"chunks whose ACL differs from their document's: {drifted}"


def _sync(run_sync: RunSync, root: Path, engine: Engine, **kwargs: Any) -> Any:
    """One sync with small chunks, then the chunk-ACL invariant."""
    report = run_sync(root, **SMALL_CHUNKS, **kwargs)
    _assert_chunk_acls_match_documents(engine)
    return report


def _documents(engine: Engine) -> dict[str, Any]:
    """source_id -> documents row, read as the owner (bypasses RLS)."""
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, source_id, content_hash, allowed_users, allowed_groups FROM documents")
        ).all()
    return {r.source_id: r for r in rows}


def _chunks_of(engine: Engine, source_id: str) -> list[Any]:
    """The document's chunks ordered by ordinal, vectors as text, read as the owner."""
    with engine.connect() as conn:
        return list(
            conn.execute(
                text(
                    "SELECT c.id, c.ordinal, c.text, CAST(c.embedding AS text) AS embedding, "
                    "c.allowed_users, c.allowed_groups "
                    "FROM chunks c JOIN documents d ON d.id = c.document_id "
                    "WHERE d.source_id = :s ORDER BY c.ordinal"
                ),
                {"s": source_id},
            ).all()
        )


def _doc_state(engine: Engine, source_id: str) -> tuple[tuple[Any, ...], list[tuple[Any, ...]]]:
    """Everything stored for one document (row incl. `updated_at`, chunks incl. ids, vectors
    and ACLs), for exact before/after comparison."""
    with engine.connect() as conn:
        doc = conn.execute(
            text(
                "SELECT id, source, source_id, title, content_hash, allowed_users, "
                "allowed_groups, updated_at FROM documents WHERE source_id = :s"
            ),
            {"s": source_id},
        ).one()
    return tuple(doc), [tuple(c) for c in _chunks_of(engine, source_id)]


def _snapshot(engine: Engine) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Every documents and chunks row, ids and vectors included."""
    with engine.connect() as conn:
        docs = conn.execute(
            text(
                "SELECT id, source, source_id, title, content_hash, allowed_users, "
                "allowed_groups, updated_at FROM documents ORDER BY id"
            )
        ).all()
        chunks = conn.execute(
            text(
                "SELECT id, document_id, ordinal, text, CAST(embedding AS text), "
                "allowed_users, allowed_groups FROM chunks ORDER BY id"
            )
        ).all()
    return [tuple(r) for r in docs], [tuple(r) for r in chunks]


def _versions(engine: Engine) -> dict[uuid.UUID, int]:
    """Every user's `acl_version` (all users, not only the ingest ones)."""
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id, acl_version FROM users")).all()
    return {user_id: int(version) for user_id, version in rows}


def _assert_deltas(
    u: IngestUsers,
    before: Mapping[uuid.UUID, int],
    after: Mapping[uuid.UUID, int],
    expected: Mapping[str, int],
) -> None:
    """Each named ingest user rose by exactly `expected[name]`; every other user by 0."""
    names = {v: k for k, v in _ids(u).items()}
    want = {names.get(uid, str(uid)): 0 for uid in after}
    want.update(expected)
    got = {names.get(uid, str(uid)): after[uid] - before[uid] for uid in after}
    assert got == want


def _visible_chunks(engine: Engine, as_role: AsRole, user_id: uuid.UUID | None) -> Counter[str]:
    """source_id -> number of chunks `user_id` can read as `rag_app` (RLS on chunks only)."""
    with as_role("rag_app", user_id) as s:
        doc_ids = [r.document_id for r in s.execute(text("SELECT document_id FROM chunks"))]
    with engine.connect() as conn:
        names = {r[0]: r[1] for r in conn.execute(text("SELECT id, source_id FROM documents"))}
    return Counter(names[d] for d in doc_ids)


def _visible_documents(as_role: AsRole, user_id: uuid.UUID | None) -> set[str]:
    with as_role("rag_app", user_id) as s:
        return set(s.execute(text("SELECT source_id FROM documents")).scalars())


def _assert_visibility(engine: Engine, as_role: AsRole, u: IngestUsers, acl: Acl) -> None:
    """Through RLS, each user (and no user) reads every chunk of exactly the documents
    `acl` lets them read, and nothing else."""
    totals = {path: len(_chunks_of(engine, path)) for path in acl}
    assert all(n >= 2 for n in totals.values()), f"each document should have chunks: {totals}"
    expected: dict[str, set[str]] = {name: set() for name in _people(u)}
    for path, (users, groups) in acl.items():
        for name in _readers(u, users, groups):
            expected[name].add(path)
    for name, user_id in _people(u).items():
        visible = _visible_chunks(engine, as_role, user_id)
        assert dict(visible) == {p: totals[p] for p in expected[name]}, name


def _ingest_initial(
    write_source: WriteSource, run_sync: RunSync, engine: Engine, u: IngestUsers
) -> tuple[Path, Acl]:
    acl = _initial_acl(u)
    root = _write(write_source, acl, {path: _body(tag) for path, tag in TAGS.items()})
    report = _sync(run_sync, root, engine)
    assert report.aborted is None and report.added == len(TAGS), report
    return root, acl


# --- failure injection --------------------------------------------------------------------


class FailureInjector:
    """Temporary BEFORE ROW triggers, created as the owner, that raise inside whichever
    transaction touches a matching row (the sync runs as `rag_ingest`; trigger functions
    need no EXECUTE grant to fire). `remove_all()` drops them; the fixture always does."""

    def __init__(self, engine: Engine, ingest_conn: Connection) -> None:
        self._engine = engine
        self._ingest_conn = ingest_conn
        self._installed: list[tuple[str, str]] = []

    def install(self, table: str, events: str, condition: str) -> None:
        name = f"test_injected_failure_{table}"
        with self._engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '10s'"))
            conn.execute(
                text(
                    f"CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ "
                    f"BEGIN IF {condition} THEN RAISE EXCEPTION 'injected test failure'; END IF; "
                    "IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END $$"
                )
            )
            conn.execute(text(f"DROP TRIGGER IF EXISTS {name} ON {table}"))
            conn.execute(
                text(
                    f"CREATE TRIGGER {name} BEFORE {events} ON {table} "
                    f"FOR EACH ROW EXECUTE FUNCTION {name}()"
                )
            )
        self._installed.append((name, table))

    def remove_all(self) -> None:
        # A sync left mid-transaction would hold locks the DROP waits for.
        if self._ingest_conn.in_transaction():
            self._ingest_conn.rollback()
        with self._engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '10s'"))
            for name, table in self._installed:
                conn.execute(text(f"DROP TRIGGER IF EXISTS {name} ON {table}"))
                conn.execute(text(f"DROP FUNCTION IF EXISTS {name}()"))
        self._installed.clear()


@pytest.fixture
def inject_failure(owner_engine: Engine, ingest_conn: Connection) -> Iterator[FailureInjector]:
    # Depends on `ingest_conn` (hence `clean_ingested`), so the triggers are dropped before
    # the cleanup deletes every document.
    injector = FailureInjector(owner_engine, ingest_conn)
    try:
        yield injector
    finally:
        injector.remove_all()


def _fail_on_chunks_of(document_id: uuid.UUID) -> str:
    """Trigger condition: any write to this document's chunks past ordinal 0 fails, so the
    change fails partway (after the first chunk was already written or removed)."""
    return (
        "(CASE WHEN TG_OP = 'INSERT' THEN NEW.document_id ELSE OLD.document_id END) "
        f"= CAST('{document_id}' AS uuid) "
        "AND (CASE WHEN TG_OP = 'INSERT' THEN NEW.ordinal ELSE OLD.ordinal END) >= 1"
    )


# --- FR-030: an access change reaches every chunk, even if the content fails ---------------

POISON = "poisonword"


class _FailingEmbedder(FakeEmbedder):
    """Fails to chunk (`token_offsets`) or embed any text containing POISON."""

    def __init__(self, stage: str) -> None:
        super().__init__()
        self.stage = stage

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.stage == "embed" and any(POISON in t for t in texts):
            raise RuntimeError("synthetic embedding failure")
        return super().embed(texts)

    def token_offsets(self, text: str) -> list[tuple[int, int]]:
        if self.stage == "chunk" and POISON in text:
            raise RuntimeError("synthetic tokenizer failure")
        return super().token_offsets(text)


# New HR file content for the second sync (None: unchanged) and the failing embedder stage.
CONTENT_STATES: dict[str, tuple[bytes | str | None, str | None]] = {
    "content-unchanged": (None, None),
    "content-unparseable": (b"hrdoc-broken \xff\xfe\x80\xc3 not utf-8\n", None),
    "content-unchunkable": (_body(POISON), "chunk"),
    "content-unembeddable": (_body(POISON), "embed"),
}


@pytest.mark.parametrize("content", list(CONTENT_STATES))
@pytest.mark.spec("002", "FR-030")
def test_acl_change_reaches_every_chunk(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    content: str,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    before = _chunks_of(owner_engine, HR_DOC)

    # HR group -> Alice only (acceptance 3.2), with the file's content in `content` state.
    new_content, failing_stage = CONTENT_STATES[content]
    acl[HR_DOC] = ([u.alice_email], [])
    _write(write_source, acl, {HR_DOC: new_content} if new_content is not None else None)
    embedder = _FailingEmbedder(failing_stage) if failing_stage else None
    report = _sync(run_sync, root, owner_engine, embedder=embedder)

    assert report.aborted is None
    doc = _documents(owner_engine)[HR_DOC]
    assert list(doc.allowed_users) == [u.alice] and list(doc.allowed_groups) == []
    after = _chunks_of(owner_engine, HR_DOC)
    # The existing chunks are the ones rewritten (none dropped, none from failed content).
    assert [(c.id, c.text) for c in after] == [(c.id, c.text) for c in before]
    for chunk in after:
        assert list(chunk.allowed_users) == [u.alice], chunk.ordinal
        assert list(chunk.allowed_groups) == [], chunk.ordinal
    # Carol (HR) lost access; Alice reads every chunk; nobody else changed.
    _assert_visibility(owner_engine, as_role, u, acl)
    if new_content is not None:
        content_failures = (SkipReason.UNPARSEABLE, SkipReason.CHANGE_FAILED)
        assert any(i.path == HR_DOC and i.reason in content_failures for i in report.issues), (
            report.issues
        )


# --- FR-057: an access-only change keeps the chunks ----------------------------------------


@pytest.mark.spec("002", "FR-057")
def test_access_only_change_updates_chunks_in_place(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    doc_before = _documents(owner_engine)[HR_DOC]
    before = {path: _chunks_of(owner_engine, path) for path in TAGS}

    acl[HR_DOC] = ([u.alice_email], [])
    _write(write_source, acl)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.issues == []
    doc_after = _documents(owner_engine)[HR_DOC]
    assert (doc_after.id, doc_after.content_hash) == (doc_before.id, doc_before.content_hash)
    after = _chunks_of(owner_engine, HR_DOC)
    # Same chunk count, identities, order, text and embeddings (acceptance 3.3, SC-004) ...
    assert [(c.id, c.ordinal, c.text, c.embedding) for c in after] == [
        (c.id, c.ordinal, c.text, c.embedding) for c in before[HR_DOC]
    ]
    # ... and only the access lists changed.
    for chunk in after:
        assert list(chunk.allowed_users) == [u.alice] and list(chunk.allowed_groups) == []
    for path in (ALICE_DOC, BOB_DOC, DAVE_DOC):
        assert _chunks_of(owner_engine, path) == before[path], path
    _assert_visibility(owner_engine, as_role, u, acl)


# --- FR-031: an access change bumps old and new readers ------------------------------------

# Changed document, its new entry, and the expected `acl_version` rise per user.
ACL_CHANGES: dict[str, tuple[str, Callable[[IngestUsers], tuple[list[str], list[str]]], dict]] = {
    # Acceptance 3.2: Alice keeps access, Carol (HR) loses it; both are affected.
    "group-narrowed-to-one-user": (
        HR_DOC,
        lambda u: ([u.alice_email], []),
        {"alice": 1, "carol": 1},
    ),
    # Bob and Carol gain access through Sales; Carol counted once.
    "user-widened-to-group": (
        ALICE_DOC,
        lambda u: ([u.alice_email], [u.sales_name]),
        {"alice": 1, "bob": 1, "carol": 1},
    ),
    "moved-to-another-user": (BOB_DOC, lambda u: ([u.dave_email], []), {"bob": 1, "dave": 1}),
}


@pytest.mark.parametrize("change", list(ACL_CHANGES))
@pytest.mark.spec("002", "FR-031")
def test_acl_change_bumps_acl_version_for_affected_users(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    change: str,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    path, new_entry, expected = ACL_CHANGES[change]
    versions = _versions(owner_engine)

    acl[path] = new_entry(u)
    _write(write_source, acl)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.issues == []
    _assert_deltas(u, versions, _versions(owner_engine), expected)
    _assert_visibility(owner_engine, as_role, u, acl)


# --- FR-032 / FR-033: a deleted file disappears and bumps its readers ----------------------

DELETIONS: dict[str, dict[str, int]] = {
    HR_DOC: {"alice": 1, "carol": 1},  # acceptance 3.1
    BOB_DOC: {"bob": 1},
}


@pytest.mark.parametrize("path", list(DELETIONS), ids=["group-document", "private-document"])
@pytest.mark.spec("002", "FR-032")
def test_deleted_file_disappears_for_everyone(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    path: str,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)

    _delete(root, acl, path)
    _write(write_source, acl)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.deleted == 1
    assert path not in _documents(owner_engine)
    assert _chunks_of(owner_engine, path) == []
    with owner_engine.connect() as conn:
        left = conn.execute(
            text("SELECT count(*) FROM chunks WHERE text LIKE :m"), {"m": f"%{TAGS[path]}%"}
        ).scalar_one()
    assert left == 0
    for name, user_id in _people(u).items():
        assert _visible_chunks(owner_engine, as_role, user_id)[path] == 0, name
        assert path not in _visible_documents(as_role, user_id), name
    # Every other document is untouched.
    _assert_visibility(owner_engine, as_role, u, acl)


@pytest.mark.parametrize("path", list(DELETIONS), ids=["group-document", "private-document"])
@pytest.mark.spec("002", "FR-033")
def test_deletion_bumps_acl_version(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    path: str,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    versions = _versions(owner_engine)

    _delete(root, acl, path)
    _write(write_source, acl)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.deleted == 1
    _assert_deltas(u, versions, _versions(owner_engine), DELETIONS[path])


# --- FR-034: a content change bumps the document's readers ---------------------------------

CONTENT_CHANGES: dict[str, dict[str, int]] = {
    HR_DOC: {"alice": 1, "carol": 1},
    DAVE_DOC: {"dave": 1},
}


@pytest.mark.parametrize("path", list(CONTENT_CHANGES), ids=["group-document", "private-document"])
@pytest.mark.spec("002", "FR-034")
def test_content_change_bumps_acl_version(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    path: str,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    versions = _versions(owner_engine)

    new_tag = f"{TAGS[path]}-v2"
    _write(write_source, acl, {path: _body(new_tag)})
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.issues == []
    _assert_deltas(u, versions, _versions(owner_engine), CONTENT_CHANGES[path])
    assert all(new_tag in c.text for c in _chunks_of(owner_engine, path))
    _assert_visibility(owner_engine, as_role, u, acl)


# --- FR-061: exactly +1 per committed document change per affected user --------------------


def _content_and_access_on_hr(u: IngestUsers, root: Path, acl: Acl) -> dict[str, str]:
    # HR -> HR + Sales with new text: Alice, Carol (old and new, two groups) and Bob (new).
    acl[HR_DOC] = ([], [u.hr_name, u.sales_name])
    return {HR_DOC: _body("hrdoc-v2")}


def _two_documents_alice_sees(u: IngestUsers, root: Path, acl: Acl) -> dict[str, str]:
    # Alice's private content changes, and HR's entry narrows to Alice.
    acl[HR_DOC] = ([u.alice_email], [])
    return {ALICE_DOC: _body("alicedoc-v2")}


def _deletion_and_access_change(u: IngestUsers, root: Path, acl: Acl) -> dict[str, str]:
    # Bob's private file is deleted; Alice's private document is shared with Carol.
    _delete(root, acl, BOB_DOC)
    acl[ALICE_DOC] = ([u.alice_email, u.carol_email], [])
    return {}


ONE_SYNC_CHANGES: dict[str, tuple[Callable[[IngestUsers, Path, Acl], dict[str, str]], dict]] = {
    "content-and-access-on-one-document": (
        _content_and_access_on_hr,
        {"alice": 1, "bob": 1, "carol": 1},
    ),
    "changes-to-two-documents-alice-sees": (_two_documents_alice_sees, {"alice": 2, "carol": 1}),
    "deletion-and-access-change-on-another": (
        _deletion_and_access_change,
        {"alice": 1, "bob": 1, "carol": 1},
    ),
}


@pytest.mark.parametrize("case", list(ONE_SYNC_CHANGES))
@pytest.mark.spec("002", "FR-061")
def test_each_document_change_bumps_affected_users_exactly_once(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    case: str,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    make_changes, expected = ONE_SYNC_CHANGES[case]
    versions = _versions(owner_engine)

    _write(write_source, acl, make_changes(u, root, acl))
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.issues == []
    after = _versions(owner_engine)
    _assert_deltas(u, versions, after, expected)
    _assert_visibility(owner_engine, as_role, u, acl)

    # Nothing left to apply: a second sync adds no further increment.
    again = _sync(run_sync, root, owner_engine)
    assert again.aborted is None and again.issues == []
    _assert_deltas(u, after, _versions(owner_engine), {})


# --- FR-060: each change commits together with its own increment ---------------------------

Observation = tuple[dict[str, Any], dict[uuid.UUID, int]]


def _observe(engine: Engine) -> Observation:
    """What any other reader sees right now: each document's hash, ACL and chunks, and every
    user's `acl_version` (committed data only)."""
    with engine.connect() as conn:
        docs = conn.execute(
            text("SELECT id, source_id, content_hash, allowed_users, allowed_groups FROM documents")
        ).all()
        chunks = conn.execute(
            text(
                "SELECT document_id, id, text, allowed_users, allowed_groups FROM chunks "
                "ORDER BY document_id, ordinal"
            )
        ).all()
        versions = conn.execute(text("SELECT id, acl_version FROM users")).all()
    per_doc: dict[uuid.UUID, list[tuple[Any, ...]]] = {}
    for c in chunks:
        per_doc.setdefault(c.document_id, []).append(tuple(c)[1:])
    state = {
        d.source_id: (
            d.content_hash,
            tuple(d.allowed_users),
            tuple(d.allowed_groups),
            tuple(per_doc.get(d.id, [])),
        )
        for d in docs
    }
    return state, {user_id: int(v) for user_id, v in versions}


def _first_arg(name: str) -> Callable[[tuple[Any, ...], dict[str, Any]], str]:
    def _get(args: tuple[Any, ...], kwargs: dict[str, Any]) -> str:
        value = args[0] if args else kwargs[name]
        return str(value.source_id if name == "change" else value)

    return _get


STORE_CHANGES = {
    "write_document": _first_arg("change"),
    "update_acl": _first_arg("source_id"),
    "delete_document": _first_arg("source_id"),
}


@pytest.mark.spec("002", "FR-060", "FR-061")
def test_acl_version_bump_commits_with_the_change(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rag.ingestion.sql_store import SqlIngestionStore

    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)

    # Observe, as another reader, just before and just after each document change.
    calls: list[tuple[str, str, Observation, Observation]] = []

    def observed(method: str) -> Callable[..., Any]:
        original = getattr(SqlIngestionStore, method)

        def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            source_id = STORE_CHANGES[method](args, kwargs)
            before = _observe(owner_engine)
            result = original(self, *args, **kwargs)
            calls.append((method, source_id, before, _observe(owner_engine)))
            return result

        return wrapper

    for method in STORE_CHANGES:
        monkeypatch.setattr(SqlIngestionStore, method, observed(method))

    # Three document changes in one sync: access (HR), deletion (Bob), content (Alice).
    acl[HR_DOC] = ([u.alice_email], [])
    _delete(root, acl, BOB_DOC)
    _write(write_source, acl, {ALICE_DOC: _body("alicedoc-v2")})
    start = _observe(owner_engine)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.issues == []
    assert sorted(source_id for _, source_id, _, _ in calls) == sorted(
        [ALICE_DOC, BOB_DOC, HR_DOC]
    ), calls
    # Nothing is committed outside the changes themselves: no early or batched-up bump.
    assert calls[0][2] == start
    for (_, _, _, after), (_, _, before, _) in pairwise(calls):
        assert after == before
    assert _observe(owner_engine) == calls[-1][3]

    # Each change is visible to other readers exactly when its own increment is.
    names = {v: k for k, v in _ids(u).items()}
    for method, source_id, (docs_before, v_before), (docs_after, v_after) in calls:
        changed = {
            p for p in set(docs_before) | set(docs_after) if docs_before.get(p) != docs_after.get(p)
        }
        assert changed == {source_id}, (method, source_id, changed)
        old = docs_before.get(source_id)
        new = docs_after.get(source_id)
        affected = _readers_by_id(u, *(old[1:3] if old else ((), ()))) | _readers_by_id(
            u, *(new[1:3] if new else ((), ()))
        )
        got = {names.get(k, str(k)): v_after[k] - v_before[k] for k in v_after}
        want = {names.get(k, str(k)): int(k in affected) for k in v_after}
        assert got == want, (method, source_id)


@pytest.mark.spec("002", "FR-060", "FR-035")
def test_failed_bump_rolls_back_its_change(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    inject_failure: FailureInjector,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    original = dict(acl)
    hr_before = _doc_state(owner_engine, HR_DOC)

    # Carol's increment cannot be written: the HR change must not be seen without it.
    inject_failure.install(
        "users",
        "UPDATE",
        f"NEW.id = CAST('{u.carol}' AS uuid) AND NEW.acl_version IS DISTINCT FROM OLD.acl_version",
    )
    acl[HR_DOC] = ([u.alice_email], [])
    _write(write_source, acl, {DAVE_DOC: _body("davedoc-v2")})
    versions = _versions(owner_engine)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None
    assert Issue(HR_DOC, SkipReason.CHANGE_FAILED) in report.issues, report.issues
    assert _doc_state(owner_engine, HR_DOC) == hr_before
    # Alice's increment (same change) is rolled back too; Dave's own change committed.
    _assert_deltas(u, versions, _versions(owner_engine), {"dave": 1})
    _assert_visibility(owner_engine, as_role, u, {**acl, HR_DOC: original[HR_DOC]})

    # Nothing half-applied blocks the retry: once the increment can commit, it all applies.
    inject_failure.remove_all()
    versions = _versions(owner_engine)
    retry = _sync(run_sync, root, owner_engine)
    assert retry.aborted is None and retry.issues == []
    _assert_deltas(u, versions, _versions(owner_engine), {"alice": 1, "carol": 1})
    _assert_visibility(owner_engine, as_role, u, acl)


# --- FR-035: a change that fails partway leaves no partial state ---------------------------


def _hr_content(u: IngestUsers, root: Path, acl: Acl) -> dict[str, str]:
    return {HR_DOC: _body("hrdoc-v2")}


def _hr_access(u: IngestUsers, root: Path, acl: Acl) -> dict[str, str]:
    acl[HR_DOC] = ([], [u.sales_name])
    return {}


def _hr_content_and_access(u: IngestUsers, root: Path, acl: Acl) -> dict[str, str]:
    acl[HR_DOC] = ([], [u.sales_name])
    return {HR_DOC: _body("hrdoc-v2")}


def _hr_deletion(u: IngestUsers, root: Path, acl: Acl) -> dict[str, str]:
    _delete(root, acl, HR_DOC)
    return {}


# Change to the HR document -> users affected once it commits (old ∪ new readers).
HR_CHANGES: dict[str, tuple[Callable[[IngestUsers, Path, Acl], dict[str, str]], set[str]]] = {
    "content": (_hr_content, {"alice", "carol"}),
    "access": (_hr_access, {"alice", "bob", "carol"}),
    "content-and-access": (_hr_content_and_access, {"alice", "bob", "carol"}),
    "deletion": (_hr_deletion, {"alice", "carol"}),
}


@pytest.mark.parametrize("change", list(HR_CHANGES))
@pytest.mark.spec("002", "FR-035")
def test_failed_change_leaves_no_partial_state(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    inject_failure: FailureInjector,
    change: str,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    original = dict(acl)
    hr_before = _doc_state(owner_engine, HR_DOC)

    # Any write to the HR document's chunks past the first one fails inside the sync.
    inject_failure.install(
        "chunks", "INSERT OR UPDATE OR DELETE", _fail_on_chunks_of(hr_before[0][0])
    )
    make_change, readers = HR_CHANGES[change]
    files = make_change(u, root, acl)
    files[DAVE_DOC] = _body("davedoc-v2")  # another document changing in the same sync
    _write(write_source, acl, files)
    versions = _versions(owner_engine)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None, "one failed document must not abort the sync"
    assert Issue(HR_DOC, SkipReason.CHANGE_FAILED) in report.issues, report.issues
    # Row, chunks (ids, text, vectors) and chunk ACLs exactly as before; no increment for
    # the HR change's users; the other document's change committed with its own.
    assert _doc_state(owner_engine, HR_DOC) == hr_before
    _assert_deltas(u, versions, _versions(owner_engine), {"dave": 1})
    assert all("davedoc-v2" in c.text for c in _chunks_of(owner_engine, DAVE_DOC))
    _assert_visibility(owner_engine, as_role, u, {**acl, HR_DOC: original[HR_DOC]})

    # No half-applied state (e.g. a new hash without its chunks) hides the change from the
    # next sync: once the failure is gone it applies in full, with exactly one increment.
    inject_failure.remove_all()
    versions = _versions(owner_engine)
    retry = _sync(run_sync, root, owner_engine)
    assert retry.aborted is None and retry.issues == []
    _assert_deltas(u, versions, _versions(owner_engine), dict.fromkeys(readers, 1))
    if HR_DOC in acl:
        _assert_visibility(owner_engine, as_role, u, acl)
        if HR_DOC in files:
            assert all("hrdoc-v2" in c.text for c in _chunks_of(owner_engine, HR_DOC))
    else:
        assert HR_DOC not in _documents(owner_engine)


# Store method that fails for HR only -> the HR change that goes through it.
FAILING_METHODS = {
    "write_document": "content",
    "update_acl": "access",
    "delete_document": "deletion",
}


@pytest.mark.parametrize("method", list(FAILING_METHODS))
@pytest.mark.spec("002", "FR-035")
def test_failed_change_does_not_stop_other_documents(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
) -> None:
    from rag.ingestion.sql_store import SqlIngestionStore

    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    original_acl = dict(acl)
    hr_before = _doc_state(owner_engine, HR_DOC)

    original = getattr(SqlIngestionStore, method)

    def fail_for_hr(self: Any, *args: Any, **kwargs: Any) -> Any:
        if STORE_CHANGES[method](args, kwargs) == HR_DOC:
            raise RuntimeError("synthetic store failure")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SqlIngestionStore, method, fail_for_hr)

    # The failing HR change, plus one change of every kind on other documents.
    files = HR_CHANGES[FAILING_METHODS[method]][0](u, root, acl)
    files[ALICE_DOC] = _body("alicedoc-v2")  # content
    _delete(root, acl, BOB_DOC)  # deletion
    acl[DAVE_DOC] = ([u.dave_email], [u.sales_name])  # access
    _write(write_source, acl, files)
    versions = _versions(owner_engine)
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None
    assert Issue(HR_DOC, SkipReason.CHANGE_FAILED) in report.issues, report.issues
    assert _doc_state(owner_engine, HR_DOC) == hr_before
    assert BOB_DOC not in _documents(owner_engine)
    assert all("alicedoc-v2" in c.text for c in _chunks_of(owner_engine, ALICE_DOC))
    # Alice: her content; Bob: his deletion + Dave's doc via Sales; Carol: Dave's doc via
    # Sales; Dave: his doc. The failed HR change adds nothing.
    _assert_deltas(
        u, versions, _versions(owner_engine), {"alice": 1, "bob": 2, "carol": 1, "dave": 1}
    )
    _assert_visibility(owner_engine, as_role, u, {**acl, HR_DOC: original_acl[HR_DOC]})


# --- FR-040: deleted and forbidden look the same ------------------------------------------


@pytest.mark.spec("002", "FR-040")
def test_deleted_and_forbidden_documents_look_identical(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    docs = _documents(owner_engine)
    chunk_ids = {path: [str(c.id) for c in _chunks_of(owner_engine, path)] for path in TAGS}

    _delete(root, acl, BOB_DOC)
    _write(write_source, acl)
    assert _sync(run_sync, root, owner_engine).deleted == 1

    queries = {
        "chunks-by-document": "SELECT id, ordinal, text FROM chunks WHERE document_id = :id",
        "chunks-by-id": "SELECT id, text FROM chunks WHERE id = ANY(CAST(:ids AS uuid[]))",
        "document-by-id": "SELECT id, source_id, title FROM documents WHERE id = :id",
        "chunks-by-text": "SELECT count(*) FROM chunks WHERE text LIKE :m",
    }
    for name, user_id in _people(u).items():
        # A document that still exists but this user may not read.
        forbidden = ALICE_DOC if name == "dave" else DAVE_DOC
        params = {
            "deleted": {"id": docs[BOB_DOC].id, "ids": chunk_ids[BOB_DOC], "m": "%bobdoc%"},
            "forbidden": {
                "id": docs[forbidden].id,
                "ids": chunk_ids[forbidden],
                "m": f"%{TAGS[forbidden]}%",
            },
        }
        with as_role("rag_app", user_id) as s:
            for label, sql in queries.items():
                deleted = s.execute(text(sql), params["deleted"]).all()
                hidden = s.execute(text(sql), params["forbidden"]).all()
                assert deleted == hidden, (name, label)
                assert deleted in ([], [(0,)]), (name, label)


# --- Membership writers and syncs never interleave (plan: "Membership changes during a sync")


@pytest.mark.spec("002", "FR-025", "FR-061")
def test_membership_writer_holding_sync_lock_refuses_sync(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    ingest_conn: Connection,
) -> None:
    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)
    # If the sync wrongly went ahead it must fail, not hang, on the writer's row locks.
    ingest_conn.execute(text("SET lock_timeout = '10s'"))
    ingest_conn.commit()

    # A change that a sync going ahead would apply.
    _write(write_source, acl, {HR_DOC: _body("hrdoc-v2")})
    stored = _snapshot(owner_engine)
    versions = _versions(owner_engine)
    membership = {"u": u.dave, "g": u.hr}

    writer = owner_engine.connect()  # a membership writer (like the generator), own session
    try:
        writer.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SYNC_LOCK_KEY})
        writer.execute(
            text("INSERT INTO user_groups (user_id, group_id) VALUES (:u, :g)"), membership
        )

        with pytest.raises(SyncRefused):
            run_sync(root, **SMALL_CHUNKS)
        assert _snapshot(owner_engine) == stored
        assert _versions(owner_engine) == versions
        _assert_chunk_acls_match_documents(owner_engine)

        # The writer finishes: its own increment for Dave (FR-036), then commit.
        writer.execute(
            text("UPDATE users SET acl_version = acl_version + 1 WHERE id = :u"), {"u": u.dave}
        )
        writer.commit()

        versions = _versions(owner_engine)
        report = _sync(run_sync, root, owner_engine)
        assert report.aborted is None and report.issues == []
        # The sync saw Dave's committed membership: he is an HR reader now and is bumped.
        _assert_deltas(u, versions, _versions(owner_engine), {"alice": 1, "carol": 1, "dave": 1})
        hr_chunks = len(_chunks_of(owner_engine, HR_DOC))
        assert _visible_chunks(owner_engine, as_role, u.dave)[HR_DOC] == hr_chunks
    finally:
        if writer.in_transaction():
            writer.rollback()
        writer.invalidate()
        writer.close()
        with owner_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM user_groups WHERE user_id = :u AND group_id = :g"), membership
            )


@pytest.mark.spec("002", "FR-025", "FR-061")
def test_membership_writer_cannot_take_sync_lock_while_sync_runs(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rag.ingestion.sql_store import SqlIngestionStore

    u = ingest_users
    root, acl = _ingest_initial(write_source, run_sync, owner_engine, u)

    def try_writer_lock() -> bool:
        with owner_engine.connect() as writer:
            got = writer.execute(
                text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": SYNC_LOCK_KEY}
            ).scalar_one()
            writer.rollback()  # releases the xact lock if it was (wrongly) granted
        return bool(got)

    attempts: list[bool] = []
    original = SqlIngestionStore.write_document

    def probing(self: Any, *args: Any, **kwargs: Any) -> Any:
        attempts.append(try_writer_lock())
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SqlIngestionStore, "write_document", probing)

    _write(write_source, acl, {HR_DOC: _body("hrdoc-v2"), ALICE_DOC: _body("alicedoc-v2")})
    report = _sync(run_sync, root, owner_engine)

    assert report.aborted is None and report.issues == []
    # While the sync runs, a membership writer cannot get in ...
    assert attempts == [False, False]
    # ... and once it ends, the lock is free again (writers are not blocked forever).
    assert try_writer_lock() is True
