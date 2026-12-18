"""Ingested chunks carry exactly their document's access list (spec 002, User Story 1), and
ingested data stays read-only for the request-serving roles (FR-042).

FR-042: spec 002's migration adds an ingestion writer role, a bookkeeping table and new
columns on `leave_records`. After it, `rag_app` (API) and `rag_reader` (SQL route) must still
have no write on documents, chunks, data tables, the table catalog, table sources or
`acl_version`. Each statement runs in a savepoint that is always rolled back, so a statement
that wrongly succeeds cannot change the seeded data.

User Story 1 (FR-026 - FR-029, FR-054, FR-056, FR-063): a temporary source folder is synced
as `rag_ingest` (`run_sync`), with a fake embedder and a small chunk size so every document
has several chunks. Each test checks the stored access arrays as the owner (bypasses RLS) and
what each ingest user, and no user at all, can read as `rag_app` through RLS. A file whose
access entry is missing, unreadable or names an unknown principal must end with nothing
stored, so to every user it looks exactly like a file that never existed.
"""

import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from rag.ingestion.base import Issue, SkipReason
from tests.conftest import IngestUsers, Seed

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]
WriteSource = Callable[[Mapping[str, bytes | str], Mapping[str, Any] | str | None], Path]
RunSync = Callable[..., Any]
AclVersion = Callable[[uuid.UUID], int]

WRITES: dict[str, str] = {
    "insert-documents": (
        "INSERT INTO documents (source, source_id, title) VALUES ('local', 'evil.md', 'evil')"
    ),
    "update-documents": "UPDATE documents SET allowed_groups = '{}'",
    "delete-documents": "DELETE FROM documents",
    "insert-chunks": (
        "INSERT INTO chunks (document_id, ordinal, text) SELECT id, 99, 'evil' FROM documents"
    ),
    "update-chunks": "UPDATE chunks SET allowed_users = '{}'",
    "delete-chunks": "DELETE FROM chunks",
    "insert-leave_records": (
        "INSERT INTO leave_records (user_id, leave_type, start_date, end_date, days) "
        "VALUES (CAST(:user AS uuid), 'annual', '2026-05-04', '2026-05-04', 1)"
    ),
    "update-leave_records": "UPDATE leave_records SET days = 30",
    # Columns added by spec 002's migration (canary note, loading file).
    "update-leave_records-note": "UPDATE leave_records SET note = 'evil'",
    "update-leave_records-source_id": "UPDATE leave_records SET source_id = NULL",
    "delete-leave_records": "DELETE FROM leave_records",
    "insert-table_catalog": (
        "INSERT INTO table_catalog (table_name, description, columns, owner_column) "
        "VALUES ('users', 'evil', '[]', 'id')"
    ),
    "update-table_catalog": "UPDATE table_catalog SET owner_column = 'id'",
    "delete-table_catalog": "DELETE FROM table_catalog",
    "insert-table_sources": (
        "INSERT INTO table_sources (source_id, table_name, content_hash) "
        "VALUES ('tables/evil.csv', 'leave_records', 'h')"
    ),
    "update-table_sources": "UPDATE table_sources SET content_hash = 'h'",
    "delete-table_sources": "DELETE FROM table_sources",
    "update-users-acl_version": "UPDATE users SET acl_version = acl_version + 1",
}

CASES = [(role, name) for role in ("rag_app", "rag_reader") for name in WRITES]


@pytest.mark.parametrize(("role", "write"), CASES, ids=[f"{r}-{w}" for r, w in CASES])
@pytest.mark.spec("002", "FR-042")
def test_request_roles_still_cannot_write_ingested_data(
    seed: Seed, as_role: AsRole, role: str, write: str
) -> None:
    params: dict[str, Any] = {"user": str(seed.alice)} if ":user" in WRITES[write] else {}
    with pytest.raises(ProgrammingError, match="permission denied"), as_role(role, seed.alice) as s:
        savepoint = s.begin_nested()
        try:
            s.execute(text(WRITES[write]), params)
        finally:
            if savepoint.is_active:
                savepoint.rollback()


# --- User Story 1: chunk ACLs and fail-closed manifest handling --------------------------

# One FakeEmbedder token per word: a 40-word file gives several 8-token chunks, so "every
# chunk" checks more than one.
SMALL_CHUNKS: dict[str, int] = {"chunk_size": 8, "overlap": 2}
UNKNOWN_EMAIL = "ingest-ghost@example.com"
UNKNOWN_GROUP = "NoSuchGroup"

ALICE_DOC = "private/alice.md"
BOB_DOC = "private/bob.md"
HR_DOC = "hr/leave-policy.txt"
MIXED_DOC = "shared/mixed.md"


def _body(tag: str, words: int = 40) -> str:
    """Synthetic text of `words` distinct words, e.g. `bobdoc0 bobdoc1 ...`."""
    return " ".join(f"{tag}{i}" for i in range(words)) + "\n"


def _entry(path: str, users: list[str] | None = None, groups: list[str] | None = None) -> dict:
    return {"path": path, "users": list(users or []), "groups": list(groups or [])}


def _manifest(*entries: dict, tables: list[dict] | None = None) -> dict[str, Any]:
    manifest: dict[str, Any] = {"version": 1, "documents": list(entries)}
    if tables is not None:
        manifest["tables"] = tables
    return manifest


def _people(u: IngestUsers) -> dict[str, uuid.UUID | None]:
    """Every ingest user, plus a request with no user at all."""
    return {"alice": u.alice, "bob": u.bob, "carol": u.carol, "dave": u.dave, "nobody": None}


def _documents(engine: Engine) -> dict[str, Any]:
    """source_id -> documents row, read as the owner (bypasses RLS)."""
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, source_id, content_hash, allowed_users, allowed_groups FROM documents")
        ).all()
    return {r.source_id: r for r in rows}


def _chunks(engine: Engine) -> dict[str, list[Any]]:
    """source_id -> its chunks ordered by ordinal, read as the owner (bypasses RLS)."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT d.source_id, c.ordinal, c.text, c.allowed_users, c.allowed_groups "
                "FROM chunks c JOIN documents d ON d.id = c.document_id "
                "ORDER BY d.source_id, c.ordinal"
            )
        ).all()
    out: dict[str, list[Any]] = {}
    for r in rows:
        out.setdefault(r.source_id, []).append(r)
    return out


def _snapshot(engine: Engine) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Every documents and chunks row, ids and vectors included, for exact comparison."""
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


def _visible_chunks(engine: Engine, as_role: AsRole, user_id: uuid.UUID | None) -> Counter[str]:
    """source_id -> number of chunks `user_id` can read as `rag_app` (RLS on chunks only;
    the source_id is looked up as the owner so a chunk is counted even if its document row
    were hidden)."""
    with as_role("rag_app", user_id) as s:
        doc_ids = [r.document_id for r in s.execute(text("SELECT document_id FROM chunks"))]
    with engine.connect() as conn:
        names = dict(conn.execute(text("SELECT id, source_id FROM documents")).tuples().all())
    return Counter(names[d] for d in doc_ids)


def _visible_documents(as_role: AsRole, user_id: uuid.UUID | None) -> set[str]:
    with as_role("rag_app", user_id) as s:
        return set(s.execute(text("SELECT source_id FROM documents")).scalars())


def _assert_gone_for_everyone(
    engine: Engine, as_role: AsRole, u: IngestUsers, source_id: str, marker: str
) -> None:
    """Nothing of `source_id` is stored, and no user (or no user at all) can read any chunk
    from it, so it looks exactly like a file that never existed."""
    assert source_id not in _documents(engine)
    assert source_id not in _chunks(engine)
    with engine.connect() as conn:
        leaked = conn.execute(
            text("SELECT count(*) FROM chunks WHERE text LIKE :m"), {"m": f"%{marker}%"}
        ).scalar_one()
    assert leaked == 0
    for name, user_id in _people(u).items():
        assert _visible_chunks(engine, as_role, user_id)[source_id] == 0, name
        assert source_id not in _visible_documents(as_role, user_id), name


@pytest.mark.spec("002", "FR-026")
def test_every_chunk_carries_its_document_acl(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    root = write_source(
        {ALICE_DOC: _body("alicedoc"), HR_DOC: _body("hrdoc"), MIXED_DOC: _body("mixeddoc")},
        _manifest(
            _entry(ALICE_DOC, users=[u.alice_email]),
            _entry(HR_DOC, groups=[u.hr_name]),
            _entry(MIXED_DOC, users=[u.dave_email, u.bob_email], groups=[u.sales_name]),
        ),
    )
    report = run_sync(root, **SMALL_CHUNKS)
    assert report.aborted is None

    expected = {
        ALICE_DOC: ({u.alice}, set()),
        HR_DOC: (set(), {u.hr}),
        MIXED_DOC: ({u.dave, u.bob}, {u.sales}),
    }
    docs = _documents(owner_engine)
    chunks = _chunks(owner_engine)
    assert set(docs) == set(expected)
    for source_id, (users, groups) in expected.items():
        doc = docs[source_id]
        assert set(doc.allowed_users) == users and len(doc.allowed_users) == len(users)
        assert set(doc.allowed_groups) == groups and len(doc.allowed_groups) == len(groups)
        assert len(chunks[source_id]) >= 2, f"{source_id} should have several chunks"
        for chunk in chunks[source_id]:
            assert sorted(chunk.allowed_users) == sorted(doc.allowed_users), source_id
            assert sorted(chunk.allowed_groups) == sorted(doc.allowed_groups), source_id

    # Through RLS: each user reads every chunk of the documents they may see, nothing else.
    total = {s: len(c) for s, c in chunks.items()}
    may_read = {
        "alice": {ALICE_DOC, HR_DOC},
        "bob": {MIXED_DOC},
        "carol": {HR_DOC, MIXED_DOC},
        "dave": {MIXED_DOC},
        "nobody": set(),
    }
    for name, user_id in _people(u).items():
        visible = _visible_chunks(owner_engine, as_role, user_id)
        assert dict(visible) == {s: total[s] for s in may_read[name]}, name


@pytest.mark.spec("002", "FR-027")
def test_group_grant_is_not_expanded_to_members(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    root = write_source({HR_DOC: _body("hrdoc")}, _manifest(_entry(HR_DOC, groups=[u.hr_name])))
    run_sync(root, **SMALL_CHUNKS)

    doc = _documents(owner_engine)[HR_DOC]
    assert list(doc.allowed_users) == []
    assert list(doc.allowed_groups) == [u.hr]
    chunks = _chunks(owner_engine)[HR_DOC]
    assert len(chunks) >= 2
    for chunk in chunks:
        # The group's identity, never its members (Alice and Carol) copied in as users.
        assert list(chunk.allowed_users) == []
        assert list(chunk.allowed_groups) == [u.hr]

    assert _visible_chunks(owner_engine, as_role, u.dave)[HR_DOC] == 0
    # A membership added after the sync applies with no re-sync, because the chunk names
    # the group: proof that no member list was frozen into it.
    params = {"u": u.dave, "g": u.hr}
    with owner_engine.begin() as conn:
        conn.execute(text("INSERT INTO user_groups (user_id, group_id) VALUES (:u, :g)"), params)
    try:
        assert _visible_chunks(owner_engine, as_role, u.dave)[HR_DOC] == len(chunks)
    finally:
        with owner_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM user_groups WHERE user_id = :u AND group_id = :g"), params
            )
    assert _visible_chunks(owner_engine, as_role, u.dave)[HR_DOC] == 0


@pytest.mark.spec("002", "FR-063")
def test_empty_access_entry_is_visible_to_no_one(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    root = write_source({BOB_DOC: _body("emptyacl")}, _manifest(_entry(BOB_DOC)))
    report = run_sync(root, **SMALL_CHUNKS)
    assert report.aborted is None

    doc = _documents(owner_engine)[BOB_DOC]
    assert list(doc.allowed_users) == [] and list(doc.allowed_groups) == []
    chunks = _chunks(owner_engine)[BOB_DOC]
    assert len(chunks) >= 2, "the chunks are stored, just with empty access lists"
    for chunk in chunks:
        assert list(chunk.allowed_users) == [] and list(chunk.allowed_groups) == []

    missing_id = uuid.uuid4()
    for name, user_id in _people(u).items():
        assert _visible_chunks(owner_engine, as_role, user_id)[BOB_DOC] == 0, name
        assert BOB_DOC not in _visible_documents(as_role, user_id), name
        # "No access" looks exactly like "no data": same answer as for a document id that
        # does not exist.
        with as_role("rag_app", user_id) as s:
            q = text("SELECT ordinal, text FROM chunks WHERE document_id = :id")
            assert s.execute(q, {"id": doc.id}).all() == s.execute(q, {"id": missing_id}).all()


# Ways an entry for BOB_DOC can be wrong in the second sync. None: no entry at all.
BAD_ENTRIES: dict[str, Callable[[IngestUsers], dict | None]] = {
    "no-entry": lambda u: None,
    "users-not-a-list": lambda u: {"path": BOB_DOC, "users": u.bob_email, "groups": []},
    "groups-missing": lambda u: {"path": BOB_DOC, "users": [u.bob_email]},
    "users-missing": lambda u: {"path": BOB_DOC, "groups": [u.sales_name]},
    "extra-key": lambda u: {"path": BOB_DOC, "users": [u.bob_email], "groups": [], "x": 1},
    "user-not-a-string": lambda u: {"path": BOB_DOC, "users": [False], "groups": []},
    "group-not-a-string": lambda u: {"path": BOB_DOC, "users": [], "groups": [1]},
}


@pytest.mark.parametrize("bad", list(BAD_ENTRIES))
@pytest.mark.spec("002", "FR-028")
def test_file_without_manifest_entry_is_visible_to_no_one(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    bad: str,
) -> None:
    u = ingest_users
    orphan = "drafts/orphan.md"
    files = {ALICE_DOC: _body("alicedoc"), BOB_DOC: _body("bobdoc"), orphan: _body("orphandoc")}

    # First sync: Bob's entry is valid; the orphan has never had an entry.
    root = write_source(
        files,
        _manifest(_entry(ALICE_DOC, users=[u.alice_email]), _entry(BOB_DOC, users=[u.bob_email])),
    )
    first = run_sync(root, **SMALL_CHUNKS)
    assert Issue(orphan, SkipReason.NO_MANIFEST_ENTRY) in first.issues
    _assert_gone_for_everyone(owner_engine, as_role, u, orphan, "orphandoc")
    assert _visible_chunks(owner_engine, as_role, u.bob)[BOB_DOC] >= 2

    # Second sync: Bob's entry is missing or unreadable, so his stored chunks must go.
    bad_entry = BAD_ENTRIES[bad](u)
    entries = [_entry(ALICE_DOC, users=[u.alice_email])]
    if bad_entry is not None:
        entries.append(bad_entry)
    write_source({}, _manifest(*entries))
    second = run_sync(root, **SMALL_CHUNKS)

    reason = SkipReason.NO_MANIFEST_ENTRY if bad_entry is None else SkipReason.UNREADABLE_ENTRY
    assert Issue(BOB_DOC, reason) in second.issues
    assert second.deleted == 1
    _assert_gone_for_everyone(owner_engine, as_role, u, BOB_DOC, "bobdoc")
    _assert_gone_for_everyone(owner_engine, as_role, u, orphan, "orphandoc")
    # Only that file fails closed: Alice's document is untouched.
    assert _visible_chunks(owner_engine, as_role, u.alice)[ALICE_DOC] >= 2


@pytest.mark.parametrize(("kind", "principal"), [("user", UNKNOWN_EMAIL), ("group", UNKNOWN_GROUP)])
@pytest.mark.spec("002", "FR-029")
def test_unknown_user_or_group_fails_closed(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    kind: str,
    principal: str,
) -> None:
    u = ingest_users
    never = "private/never.md"
    reason = SkipReason.UNKNOWN_USER if kind == "user" else SkipReason.UNKNOWN_GROUP

    def bad(path: str) -> dict:
        # A known principal next to the unknown one: the whole entry still fails closed.
        if kind == "user":
            return _entry(path, users=[u.bob_email, principal], groups=[u.sales_name])
        return _entry(path, users=[u.bob_email], groups=[u.sales_name, principal])

    # First sync: Bob's entry is valid; `never.md` names the unknown principal from the start.
    root = write_source(
        {ALICE_DOC: _body("alicedoc"), BOB_DOC: _body("bobdoc"), never: _body("neverdoc")},
        _manifest(
            _entry(ALICE_DOC, users=[u.alice_email]),
            _entry(BOB_DOC, users=[u.bob_email], groups=[u.sales_name]),
            bad(never),
        ),
    )
    first = run_sync(root, **SMALL_CHUNKS)
    assert Issue(never, reason, principal) in first.issues
    _assert_gone_for_everyone(owner_engine, as_role, u, never, "neverdoc")
    assert _visible_chunks(owner_engine, as_role, u.carol)[BOB_DOC] >= 2

    # Second sync: Bob's entry now names the unknown principal; his stored chunks must go.
    write_source(
        {},
        _manifest(_entry(ALICE_DOC, users=[u.alice_email]), bad(BOB_DOC), bad(never)),
    )
    second = run_sync(root, **SMALL_CHUNKS)

    assert Issue(BOB_DOC, reason, principal) in second.issues
    assert second.deleted == 1
    _assert_gone_for_everyone(owner_engine, as_role, u, BOB_DOC, "bobdoc")
    _assert_gone_for_everyone(owner_engine, as_role, u, never, "neverdoc")
    assert _visible_chunks(owner_engine, as_role, u.alice)[ALICE_DOC] >= 2


# Manifests that are unparseable as a whole. Callables get the ingest users so wrong-but-
# plausible manifests can still name real principals.
UNUSABLE_MANIFESTS: dict[str, Callable[[IngestUsers], Mapping[str, Any] | str | None]] = {
    "absent": lambda u: None,
    "not-yaml": lambda u: "version: 1\ndocuments: [\n  {path: private/alice.md\n",
    "not-a-mapping": lambda u: "- version\n- 1\n",
    "duplicate-top-level-key": lambda u: (
        f"version: 1\ndocuments: []\ndocuments:\n"
        f"  - {{path: {ALICE_DOC}, users: [{u.bob_email}], groups: []}}\n"
    ),
    "duplicate-key-in-entry": lambda u: (
        f"version: 1\ndocuments:\n"
        f"  - path: {ALICE_DOC}\n    users: [{u.alice_email}]\n"
        f"    users: [{u.bob_email}]\n    groups: []\n"
    ),
    "wrong-version": lambda u: {"version": 2, "documents": [_entry(ALICE_DOC, [u.bob_email])]},
    "version-as-string": lambda u: {"version": "1", "documents": []},
    "version-missing": lambda u: {"documents": [_entry(ALICE_DOC, users=[u.bob_email])]},
    "documents-not-a-list": lambda u: {"version": 1, "documents": {"path": ALICE_DOC}},
    "tables-not-a-list": lambda u: {"version": 1, "documents": [], "tables": "leave_records"},
    "unknown-top-level-key": lambda u: {"version": 1, "documents": [], "public": True},
}


@pytest.mark.parametrize("corruption", list(UNUSABLE_MANIFESTS))
@pytest.mark.spec("002", "FR-054")
def test_unparseable_manifest_changes_nothing(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    acl_version: AclVersion,
    corruption: str,
) -> None:
    u = ingest_users
    root = write_source(
        {ALICE_DOC: _body("alicedoc"), HR_DOC: _body("hrdoc"), MIXED_DOC: _body("mixeddoc")},
        _manifest(
            _entry(ALICE_DOC, users=[u.alice_email]),
            _entry(HR_DOC, groups=[u.hr_name]),
            _entry(MIXED_DOC, users=[u.dave_email], groups=[u.sales_name]),
        ),
    )
    assert run_sync(root, **SMALL_CHUNKS).aborted is None

    stored = _snapshot(owner_engine)
    assert stored[0] and stored[1], "the first sync should have stored documents and chunks"
    users = [u.alice, u.bob, u.carol, u.dave]
    versions = {user_id: acl_version(user_id) for user_id in users}
    visible = {
        name: _visible_chunks(owner_engine, as_role, user_id)
        for name, user_id in _people(u).items()
    }

    # Second sync: the manifest is unusable, and the folder changed in ways a sync that
    # went ahead would act on (edited, new and deleted files).
    write_source(
        {ALICE_DOC: _body("alicedoc-edited"), "private/new.md": _body("newdoc")},
        UNUSABLE_MANIFESTS[corruption](u),
    )
    (root / HR_DOC).unlink()
    report = run_sync(root, **SMALL_CHUNKS)

    assert report.aborted == SkipReason.MANIFEST_UNUSABLE
    assert (report.added, report.updated, report.deleted) == (0, 0, 0)
    assert _snapshot(owner_engine) == stored
    assert {user_id: acl_version(user_id) for user_id in users} == versions
    for name, user_id in _people(u).items():
        assert _visible_chunks(owner_engine, as_role, user_id) == visible[name], name


@pytest.mark.spec("002", "FR-056")
def test_manifest_is_not_ingested(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    # Even an entry for the manifest itself must not make it a document.
    root = write_source(
        {ALICE_DOC: _body("alicedoc")},
        _manifest(
            _entry(ALICE_DOC, users=[u.alice_email]),
            _entry("_access.yaml", users=[u.bob_email], groups=[u.sales_name]),
        ),
    )
    report = run_sync(root, **SMALL_CHUNKS)
    assert report.aborted is None

    assert set(_documents(owner_engine)) == {ALICE_DOC}
    with owner_engine.connect() as conn:
        leaked = conn.execute(
            text(
                "SELECT count(*) FROM chunks "
                "WHERE text LIKE '%version%' OR text LIKE :a OR text LIKE :b"
            ),
            {"a": f"%{u.alice_email}%", "b": f"%{u.bob_email}%"},
        ).scalar_one()
        tables = conn.execute(text("SELECT count(*) FROM table_sources")).scalar_one()
    assert leaked == 0
    assert tables == 0
    assert dict(_visible_chunks(owner_engine, as_role, u.bob)) == {}
    assert dict(_visible_chunks(owner_engine, as_role, u.carol)) == {}


# Entries for BOB_DOC whose path is malformed or listed more than once: the file must end up
# visible to no one (FR-028), whatever the entry's principals say.
BAD_PATHS: dict[str, Callable[[IngestUsers], dict[str, Any]]] = {
    "dot-dot-segment": lambda u: _manifest(_entry("private/../private/bob.md", [u.bob_email])),
    "dot-segment": lambda u: _manifest(_entry("./private/bob.md", [u.bob_email])),
    "double-slash": lambda u: _manifest(_entry("private//bob.md", [u.bob_email])),
    "backslash": lambda u: _manifest(_entry("private\\bob.md", [u.bob_email])),
    "absolute": lambda u: _manifest(_entry("/private/bob.md", [u.bob_email])),
    "duplicate-conflicting": lambda u: _manifest(
        _entry(BOB_DOC, [u.bob_email]), _entry(BOB_DOC, [u.alice_email])
    ),
    "duplicate-identical": lambda u: _manifest(
        _entry(BOB_DOC, [u.bob_email]), _entry(BOB_DOC, [u.bob_email])
    ),
    "duplicate-document-and-table": lambda u: _manifest(
        _entry(BOB_DOC, [u.bob_email]), tables=[{"path": BOB_DOC, "table": "leave_records"}]
    ),
}


@pytest.mark.parametrize("case", list(BAD_PATHS))
@pytest.mark.spec("002", "FR-028")
def test_bad_or_duplicate_manifest_path_is_visible_to_no_one(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    case: str,
) -> None:
    u = ingest_users
    root = write_source({BOB_DOC: _body("bobdoc")}, _manifest(_entry(BOB_DOC, [u.bob_email])))
    run_sync(root, **SMALL_CHUNKS)
    assert _visible_chunks(owner_engine, as_role, u.bob)[BOB_DOC] >= 2

    write_source({}, BAD_PATHS[case](u))
    report = run_sync(root, **SMALL_CHUNKS)

    assert report.aborted is None, "one bad entry must not abort the whole sync"
    fail_closed = (SkipReason.NO_MANIFEST_ENTRY, SkipReason.UNREADABLE_ENTRY)
    assert any(i.path == BOB_DOC and i.reason in fail_closed for i in report.issues), (
        f"the report should name {BOB_DOC}"
    )
    _assert_gone_for_everyone(owner_engine, as_role, u, BOB_DOC, "bobdoc")


@pytest.mark.spec("002", "FR-028")
def test_manifest_path_outside_source_is_not_ingested(
    owner_engine: Engine,
    as_role: AsRole,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    root = write_source({ALICE_DOC: _body("alicedoc")}, None)
    # A file next to the source folder (like the canary register) that an entry tries to
    # reach with `../`.
    (root.parent / "outside.md").write_text(_body("outsidedoc"), encoding="utf-8")
    write_source(
        {},
        _manifest(
            _entry(ALICE_DOC, users=[u.alice_email]),
            _entry("../outside.md", users=[u.bob_email], groups=[u.hr_name, u.sales_name]),
        ),
    )
    report = run_sync(root, **SMALL_CHUNKS)

    assert report.aborted is None
    assert set(_documents(owner_engine)) == {ALICE_DOC}
    for source_id in ("../outside.md", "outside.md"):
        _assert_gone_for_everyone(owner_engine, as_role, u, source_id, "outsidedoc")
