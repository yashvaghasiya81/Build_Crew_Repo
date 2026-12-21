"""Sync behavior and the sync report (spec 002, US1: FR-020, FR-023, FR-024, FR-025, FR-059,
and the sync side of FR-009).

Every test syncs a temporary source folder as `rag_ingest` (see `run_sync` in
tests/conftest.py) with synthetic users and text only. "Nothing changed" is checked by
comparing a full owner-side snapshot of documents, chunks, leave rows, the table catalog,
table sources and every user's `acl_version` before and after.

The FR-059 cases live in `REPORT_CASES`; later tasks append theirs there (US3: unparseable
file, failed document change; US5: no or unknown target table, unknown row owner).
"""

import io
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fpdf import FPDF
from pypdf import PdfWriter
from sqlalchemy import Connection, Engine, text

from rag.ingestion.base import SYNC_LOCK_KEY, Issue, SkipReason, SyncRefused
from tests.conftest import IngestUsers, WriteSource
from tests.ingestion_fakes import FakeEmbedder

RunSync = Callable[..., Any]

# --- helpers -------------------------------------------------------------------------------


def _doc(path: str, users: Sequence[str] = (), groups: Sequence[str] = ()) -> dict[str, Any]:
    """A valid document entry of the access manifest."""
    return {"path": path, "users": list(users), "groups": list(groups)}


def _manifest(*documents: Mapping[str, Any]) -> dict[str, Any]:
    return {"version": 1, "documents": [dict(d) for d in documents]}


def _text(topic: str) -> str:
    """Synthetic document text with enough words for at least one chunk."""
    return f"Synthetic test note about {topic}. " * 5


def _blank_pdf() -> bytes:
    """A valid one-page PDF with no text on it."""
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _text_pdf(lines: Sequence[str] = ()) -> bytes:
    """A valid PDF with one line of synthetic text per page."""
    lines = lines or [
        "Quarterly report alpha covers synthetic travel budgets.",
        "Quarterly report bravo covers synthetic office supplies.",
        "Quarterly report charlie covers synthetic training plans.",
    ]
    pdf = FPDF()
    pdf.set_font("Helvetica", size=12)
    for line in lines:
        pdf.add_page()
        pdf.cell(text=line)
    return bytes(pdf.output())


# Starts like a PDF but cannot be parsed as one (same bytes as tests/unit/ingestion/test_parse).
_CORRUPT_PDF = b"%PDF-1.7\nthis is not really a pdf \x00\xff\x13"

# Small chunks so every document in the US3 tests has several of them.
SMALL = {"chunk_size": 8, "overlap": 2}


def _words(prefix: str, n: int) -> str:
    """`n` distinct words that all carry `prefix`, so any chunk of it can be recognised."""
    return " ".join(f"{prefix}{i}" for i in range(n))


def _document_row(engine: Engine, source_id: str) -> dict[str, Any] | None:
    """The full `documents` row (incl. id, content_hash, ACL, updated_at) as JSON."""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT to_jsonb(d) FROM documents d WHERE d.source_id = :s"), {"s": source_id}
        ).scalar_one_or_none()
    return dict(row) if row is not None else None


def _chunk_rows(engine: Engine, source_id: str) -> list[dict[str, Any]]:
    """Every chunk of one document, ordered by ordinal; the embedding is compared as text."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.id::text AS id, c.document_id::text AS document_id, c.ordinal, "
                "c.text, c.embedding::text AS embedding, c.allowed_users, c.allowed_groups "
                "FROM chunks c JOIN documents d ON d.id = c.document_id "
                "WHERE d.source_id = :s ORDER BY c.ordinal"
            ),
            {"s": source_id},
        ).mappings()
        return [dict(r) for r in rows]


def _content(chunks: Sequence[Mapping[str, Any]]) -> list[tuple[str, int, str, str]]:
    """What FR-015/FR-057 keep: chunk identity, order, text and embedding (not the ACL)."""
    return [(c["id"], c["ordinal"], c["text"], c["embedding"]) for c in chunks]


def _fail_write_for(monkeypatch: pytest.MonkeyPatch, store: type, source_id: str) -> None:
    """Make `store.write_document` raise for one document only; others write normally."""
    original = store.write_document  # type: ignore[attr-defined]

    def failing(self: Any, change: Any) -> None:
        if change.source_id == source_id:
            raise RuntimeError("synthetic store failure")
        original(self, change)

    monkeypatch.setattr(store, "write_document", failing)


_SNAPSHOT_QUERIES = {
    "documents": "SELECT to_jsonb(t)::text FROM documents t ORDER BY 1",
    "chunks": (
        "SELECT jsonb_build_object('id', id, 'document_id', document_id, 'ordinal', ordinal, "
        "'text', text, 'embedding', embedding::text, 'allowed_users', allowed_users, "
        "'allowed_groups', allowed_groups)::text FROM chunks ORDER BY 1"
    ),
    "leave_records": "SELECT to_jsonb(t)::text FROM leave_records t ORDER BY 1",
    "table_catalog": "SELECT to_jsonb(t)::text FROM table_catalog t ORDER BY 1",
    "table_sources": "SELECT to_jsonb(t)::text FROM table_sources t ORDER BY 1",
    "acl_versions": "SELECT id::text || ':' || acl_version FROM users ORDER BY 1",
}


def _snapshot(engine: Engine) -> dict[str, list[str]]:
    """Everything a sync may change, read as the owner (RLS bypassed)."""
    with engine.connect() as conn:
        return {
            name: [row[0] for row in conn.execute(text(sql))]
            for name, sql in _SNAPSHOT_QUERIES.items()
        }


def _chunk_count(engine: Engine, source_id: str) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text(
                    "SELECT count(*) FROM chunks c JOIN documents d ON d.id = c.document_id "
                    "WHERE d.source_id = :s"
                ),
                {"s": source_id},
            ).scalar_one()
        )


def _stored_source_ids(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return set(conn.execute(text("SELECT source_id FROM documents")).scalars())


def _seed_folder(write_source: WriteSource, users: IngestUsers) -> Path:
    """A small, valid source folder: a private document and a group document."""
    return write_source(
        {"alice/private.md": _text("Alice's plans"), "hr/policy.txt": _text("leave policy")},
        _manifest(
            _doc("alice/private.md", users=[users.alice_email]),
            _doc("hr/policy.txt", groups=[users.hr_name]),
        ),
    )


def _change_folder(write_source: WriteSource, root: Path, users: IngestUsers) -> None:
    """Changes to `_seed_folder` that a working sync would apply: one file removed, one
    added, so a sync that is not refused or aborted would change the database."""
    (root / "hr/policy.txt").unlink()
    write_source(
        {"bob/notes.md": _text("Bob's notes")},
        _manifest(
            _doc("alice/private.md", users=[users.alice_email]),
            _doc("bob/notes.md", users=[users.bob_email]),
        ),
    )


# --- FR-020 --------------------------------------------------------------------------------


@pytest.mark.spec("002", "FR-020")
def test_empty_document_has_no_chunks(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    empty = ["empty.txt", "blank.md", "blank.pdf"]
    root = write_source(
        {
            "empty.txt": "",
            "blank.md": "   \n\t\n  \n",
            "blank.pdf": _blank_pdf(),
            "full.md": _text("a document that does have text"),
        },
        _manifest(*(_doc(p, users=[ingest_users.alice_email]) for p in [*empty, "full.md"])),
    )

    run_sync(root)

    for path in empty:
        assert _chunk_count(owner_engine, path) == 0, path
    # Control: the sync did store chunks for the document that has text.
    assert _chunk_count(owner_engine, "full.md") >= 1


# --- FR-023 --------------------------------------------------------------------------------


@pytest.mark.spec("002", "FR-023")
def test_sync_reports_counts(
    ingest_users: IngestUsers, write_source: WriteSource, run_sync: RunSync
) -> None:
    u = ingest_users
    root = write_source(
        {
            "a.md": _text("a"),
            "b.md": _text("b"),
            "c.txt": _text("c"),
            "keep.md": _text("keep"),
            "photo.png": b"\x89PNG\r\n\x1a\n synthetic image bytes",
            "orphan.md": _text("a file nobody listed"),
        },
        _manifest(
            _doc("a.md", users=[u.alice_email]),
            _doc("b.md", groups=[u.hr_name]),
            _doc("c.txt", users=[u.bob_email]),
            _doc("keep.md", users=[u.dave_email]),
            _doc("photo.png", users=[u.alice_email]),
        ),
    )

    first = run_sync(root)

    # 4 documents stored; photo.png (unsupported) and orphan.md (no entry) skipped.
    assert (first.added, first.updated, first.unchanged, first.deleted, first.skipped) == (
        4,
        0,
        0,
        0,
        2,
    )

    # Second sync: a.md and b.md untouched; c.txt deleted (file and entry); keep.md loses
    # its entry (fail closed: its stored document is deleted and the file is skipped);
    # new.md added; photo.png and orphan.md still skipped.
    (root / "c.txt").unlink()
    write_source(
        {"new.md": _text("new")},
        _manifest(
            _doc("a.md", users=[u.alice_email]),
            _doc("b.md", groups=[u.hr_name]),
            _doc("new.md", users=[u.carol_email]),
            _doc("photo.png", users=[u.alice_email]),
        ),
    )

    second = run_sync(root)

    assert (second.added, second.updated, second.unchanged, second.deleted, second.skipped) == (
        1,
        0,
        2,
        2,
        3,
    )


# --- FR-024 --------------------------------------------------------------------------------


def _absent(root: Path) -> Path:
    return root.parent / "no-such-folder"


def _removed(root: Path) -> Path:
    shutil.rmtree(root)
    return root


def _a_file(root: Path) -> Path:
    path = root.parent / "not-a-folder.txt"
    path.write_text("synthetic", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "missing",
    [_absent, _removed, _a_file],
    ids=["path-never-existed", "folder-removed-after-sync", "path-is-a-file"],
)
@pytest.mark.spec("002", "FR-024")
def test_missing_source_folder_changes_nothing(
    missing: Callable[[Path], Path],
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    root = _seed_folder(write_source, ingest_users)
    run_sync(root)
    before = _snapshot(owner_engine)
    assert before["documents"], "the first sync must have stored documents"

    report = run_sync(missing(root))

    assert report.aborted == SkipReason.SOURCE_MISSING
    assert _snapshot(owner_engine) == before


# --- FR-025 --------------------------------------------------------------------------------


@pytest.mark.spec("002", "FR-025")
def test_concurrent_sync_is_refused(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    root = _seed_folder(write_source, ingest_users)
    run_sync(root)
    _change_folder(write_source, root, ingest_users)
    before = _snapshot(owner_engine)

    # Another sync: a separate session holding the sync's advisory lock.
    holder = owner_engine.connect()
    try:
        holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": SYNC_LOCK_KEY})
        holder.commit()

        with pytest.raises(SyncRefused):
            run_sync(root)

        assert _snapshot(owner_engine) == before
    finally:
        holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": SYNC_LOCK_KEY})
        holder.commit()
        holder.invalidate()
        holder.close()

    # Once the other sync is gone, the same sync runs and applies the change.
    report = run_sync(root)
    assert report.aborted is None
    assert _stored_source_ids(owner_engine) == {"alice/private.md", "bob/notes.md"}


# --- FR-009 (sync side) --------------------------------------------------------------------


def _sync_with_register(root: Path, conn: Connection, register_path: Path) -> Any:
    from rag.ingestion.connectors.local import LocalConnector
    from rag.ingestion.service import sync
    from rag.ingestion.sql_store import SqlIngestionStore

    return sync(
        LocalConnector(root),
        SqlIngestionStore(conn),
        FakeEmbedder(),
        chunk_size=510,
        overlap=64,
        register_path=register_path,
    )


def _register_at_root(root: Path) -> Path:
    path = root / "canaries.json"
    path.write_text('{"ingest-alice@example.com": "CANARY-TEST-0000000000"}', encoding="utf-8")
    return path


def _register_in_subfolder(root: Path) -> Path:
    return root / "processed" / "canaries.json"


def _register_via_dotdot(root: Path) -> Path:
    # Lexically outside a subfolder, but resolves inside the root.
    return root / "x" / ".." / "canaries.json"


@pytest.mark.parametrize(
    "register",
    [_register_at_root, _register_in_subfolder, _register_via_dotdot],
    ids=["file-at-root", "in-subfolder", "dotdot-resolving-inside"],
)
@pytest.mark.spec("002", "FR-009")
def test_sync_refuses_canary_register_inside_source_folder(
    register: Callable[[Path], Path],
    owner_engine: Engine,
    ingest_users: IngestUsers,
    ingest_conn: Connection,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    root = _seed_folder(write_source, ingest_users)
    run_sync(root)
    _change_folder(write_source, root, ingest_users)
    register_path = register(root)
    before = _snapshot(owner_engine)

    report = _sync_with_register(root, ingest_conn, register_path)

    assert report.aborted == SkipReason.REGISTER_IN_SOURCE
    assert _snapshot(owner_engine) == before


@pytest.mark.parametrize(
    "outside",
    ["processed/canaries.json", "source-register/canaries.json"],
    ids=["sibling-folder", "sibling-sharing-the-root-name-prefix"],
)
@pytest.mark.spec("002", "FR-009")
def test_sync_runs_when_canary_register_is_outside_source_folder(
    outside: str,
    owner_engine: Engine,
    ingest_users: IngestUsers,
    ingest_conn: Connection,
    write_source: WriteSource,
    source_dir: Path,
) -> None:
    root = _seed_folder(write_source, ingest_users)
    register_path = source_dir.parent / outside

    report = _sync_with_register(root, ingest_conn, register_path)

    assert report.aborted is None
    assert _stored_source_ids(owner_engine) == {"alice/private.md", "hr/policy.txt"}


# --- FR-015 (US3) ---------------------------------------------------------------------------


@pytest.mark.spec("002", "FR-015")
def test_unparseable_file_keeps_old_chunks(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    manifest = _manifest(_doc("report.pdf", users=[u.alice_email]))
    root = write_source({"report.pdf": _text_pdf()}, manifest)
    run_sync(root, **SMALL)
    before = _chunk_rows(owner_engine, "report.pdf")
    assert len(before) >= 2, "the good PDF must have been stored as several chunks"

    # A new, corrupt version of the same file; its manifest entry is unchanged.
    write_source({"report.pdf": _CORRUPT_PDF}, manifest)
    report = run_sync(root, **SMALL)

    assert report.aborted is None
    assert [i for i in report.issues if i.path == "report.pdf"] == [
        Issue("report.pdf", SkipReason.UNPARSEABLE)
    ]
    # Same chunks: identities, order, text, embeddings and access lists all as before.
    assert _chunk_rows(owner_engine, "report.pdf") == before


@pytest.mark.spec("002", "FR-015", "FR-030")
def test_unparseable_file_still_gets_its_access_change(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    root = write_source(
        {"report.pdf": _text_pdf()}, _manifest(_doc("report.pdf", users=[u.alice_email]))
    )
    run_sync(root, **SMALL)
    before = _chunk_rows(owner_engine, "report.pdf")
    assert len(before) >= 2, "the good PDF must have been stored as several chunks"
    document_id = before[0]["document_id"]

    # In one sync: the file becomes unparseable AND its entry moves from Alice to HR.
    write_source({"report.pdf": _CORRUPT_PDF}, _manifest(_doc("report.pdf", groups=[u.hr_name])))
    report = run_sync(root, **SMALL)

    assert report.aborted is None
    assert [i for i in report.issues if i.path == "report.pdf"] == [
        Issue("report.pdf", SkipReason.UNPARSEABLE)
    ]
    after = _chunk_rows(owner_engine, "report.pdf")
    # Content kept exactly (FR-015)...
    assert _content(after) == _content(before)
    assert {c["document_id"] for c in after} == {document_id}
    # ...but the access change reached the document and every chunk (FR-030).
    doc = _document_row(owner_engine, "report.pdf")
    assert doc is not None
    assert (doc["allowed_users"], doc["allowed_groups"]) == ([], [str(u.hr)])
    for chunk in after:
        assert (chunk["allowed_users"], chunk["allowed_groups"]) == ([], [u.hr])


# --- FR-021 (US3) ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "other_change", [False, True], ids=["nothing-changed", "other-file-changed"]
)
@pytest.mark.spec("002", "FR-021")
def test_unchanged_file_is_not_rewritten(
    other_change: bool,
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
    acl_version: Callable[[Any], int],
) -> None:
    u = ingest_users
    manifest = _manifest(
        _doc("dave/keep.md", users=[u.dave_email]),
        _doc("hr/shared.txt", groups=[u.hr_name]),
        _doc("bob/other.md", users=[u.bob_email]),
    )
    root = write_source(
        {
            "dave/keep.md": _words("keepword", 20),
            "hr/shared.txt": _words("sharedword", 20),
            "bob/other.md": _words("otherword", 20),
        },
        manifest,
    )
    run_sync(root, **SMALL)
    unchanged = ["dave/keep.md", "hr/shared.txt"]
    docs_before = {p: _document_row(owner_engine, p) for p in unchanged}
    chunks_before = {p: _chunk_rows(owner_engine, p) for p in unchanged}
    snapshot_before = _snapshot(owner_engine)
    # Alice and Carol (HR) and Dave can see only the unchanged documents; Bob sees other.md.
    readers_of_unchanged = [u.alice, u.carol, u.dave]
    versions_before = {user: acl_version(user) for user in readers_of_unchanged}

    if other_change:
        write_source({"bob/other.md": _words("editedword", 12)}, manifest)
    embedder = FakeEmbedder()
    report = run_sync(root, embedder=embedder, **SMALL)

    assert report.aborted is None
    for path in unchanged:
        assert _document_row(owner_engine, path) == docs_before[path], path  # incl. updated_at
        assert _chunk_rows(owner_engine, path) == chunks_before[path], path
    # The unchanged documents were not re-embedded.
    assert not [t for t in embedder.embedded if "keepword" in t or "sharedword" in t]
    assert {user: acl_version(user) for user in readers_of_unchanged} == versions_before
    if other_change:
        # Control: the sync did process the changed file.
        assert any("editedword" in t for t in embedder.embedded)
    else:
        assert embedder.embedded == []
        # Nothing at all changed, including every user's acl_version.
        assert _snapshot(owner_engine) == snapshot_before


# --- FR-022 (US3) ---------------------------------------------------------------------------


@pytest.mark.spec("002", "FR-022")
def test_changed_content_replaces_all_chunks(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: RunSync,
) -> None:
    u = ingest_users
    manifest = _manifest(_doc("alice/plan.md", users=[u.alice_email]))
    root = write_source({"alice/plan.md": _words("oldword", 40)}, manifest)
    run_sync(root, **SMALL)
    before = _chunk_rows(owner_engine, "alice/plan.md")
    assert len(before) >= 4, "the old version must have been stored as several chunks"
    document_id = before[0]["document_id"]

    # A shorter new version: leftover old chunks (high ordinals) would be easy to miss.
    write_source({"alice/plan.md": _words("newword", 14)}, manifest)
    report = run_sync(root, **SMALL)

    assert report.aborted is None
    after = _chunk_rows(owner_engine, "alice/plan.md")
    assert after, "the new version must have chunks"
    assert not [c for c in after if "oldword" in c["text"]]
    assert all("newword" in c["text"] for c in after)
    assert not {c["text"] for c in before} & {c["text"] for c in after}
    assert [c["ordinal"] for c in after] == list(range(len(after)))
    assert {c["document_id"] for c in after} == {document_id}
    # No stray chunk of the old content anywhere in the table, under any document.
    with owner_engine.connect() as conn:
        stray = conn.execute(text("SELECT count(*) FROM chunks WHERE text LIKE '%oldword%'"))
        assert stray.scalar_one() == 0


# --- FR-023 (US3): content and access changes count as updated --------------------------------


@pytest.mark.spec("002", "FR-023")
def test_sync_counts_content_and_access_changes_as_updated(
    ingest_users: IngestUsers, write_source: WriteSource, run_sync: RunSync
) -> None:
    u = ingest_users
    root = write_source(
        {
            "content.md": _words("contentword", 12),
            "access.md": _words("accessword", 12),
            "both.md": _words("bothword", 12),
            "same.md": _words("sameword", 12),
        },
        _manifest(
            _doc("content.md", users=[u.alice_email]),
            _doc("access.md", users=[u.bob_email]),
            _doc("both.md", users=[u.carol_email]),
            _doc("same.md", users=[u.dave_email]),
        ),
    )
    first = run_sync(root, **SMALL)
    assert first.added == 4

    # content.md: content only; access.md: entry only; both.md: content and entry (one file,
    # counted once); same.md: untouched.
    write_source(
        {"content.md": _words("contentedit", 10), "both.md": _words("bothedit", 10)},
        _manifest(
            _doc("content.md", users=[u.alice_email]),
            _doc("access.md", users=[u.carol_email]),
            _doc("both.md", groups=[u.sales_name]),
            _doc("same.md", users=[u.dave_email]),
        ),
    )
    second = run_sync(root, **SMALL)

    assert second.aborted is None
    assert (second.added, second.updated, second.unchanged, second.deleted, second.skipped) == (
        0,
        3,
        1,
        0,
        0,
    )


@pytest.mark.spec("002", "FR-059")
def test_failed_document_change_does_not_stop_other_documents(
    owner_engine: Engine,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    source_dir: Path,
    run_sync: RunSync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _failed_document_change(
        Ctx(write_source, source_dir, ingest_users, run_sync, monkeypatch)
    )
    failed_before = _chunk_rows(owner_engine, "fail.md")

    report = run_sync(root)

    assert report.aborted is None
    assert Issue("fail.md", SkipReason.CHANGE_FAILED) in report.issues
    # The other changed document was still written.
    assert any("ok, edited" in c["text"] for c in _chunk_rows(owner_engine, "ok.md"))
    # The failed one is exactly as before (nothing half-written).
    assert _chunk_rows(owner_engine, "fail.md") == failed_before


# --- FR-059 --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ctx:
    """What a report case may use to build its source folder. `run_sync` lets a case
    sync once before the checked sync (e.g. US3's "unparseable file" needs a prior good
    version)."""

    write_source: WriteSource
    source_dir: Path
    users: IngestUsers
    run_sync: RunSync
    # US3 (T028): lets a case make one store write fail during the checked sync.
    monkeypatch: pytest.MonkeyPatch | None = None


@dataclass(frozen=True)
class ReportCase:
    """One FR-059 case: `setup` builds the folder and returns the root to sync. Exactly one
    of `issue` (the one issue the report must hold for `issue.path`) or `aborted` is set."""

    id: str
    setup: Callable[[Ctx], Path]
    issue: Issue | None = None
    aborted: SkipReason | None = None


def _unsupported_type(c: Ctx) -> Path:
    return c.write_source(
        {"ok.md": _text("ok"), "photo.png": b"\x89PNG\r\n\x1a\n synthetic image bytes"},
        _manifest(
            _doc("ok.md", users=[c.users.alice_email]),
            _doc("photo.png", users=[c.users.alice_email]),
        ),
    )


def _no_text(c: Ctx) -> Path:
    return c.write_source(
        {"ok.md": _text("ok"), "empty.txt": "  \n\t\n"},
        _manifest(
            _doc("ok.md", users=[c.users.alice_email]),
            _doc("empty.txt", users=[c.users.alice_email]),
        ),
    )


def _no_manifest_entry(c: Ctx) -> Path:
    return c.write_source(
        {"ok.md": _text("ok"), "orphan.md": _text("a file nobody listed")},
        _manifest(_doc("ok.md", users=[c.users.alice_email])),
    )


def _unreadable_entry(c: Ctx) -> Path:
    manifest = _manifest(_doc("ok.md", users=[c.users.alice_email]))
    manifest["documents"].append({"path": "bad.md", "users": [c.users.alice_email]})  # no groups
    return c.write_source({"ok.md": _text("ok"), "bad.md": _text("bad entry")}, manifest)


def _unknown_user(c: Ctx) -> Path:
    return c.write_source(
        {"ok.md": _text("ok"), "ghost.md": _text("for a user who does not exist")},
        _manifest(
            _doc("ok.md", users=[c.users.alice_email]),
            _doc("ghost.md", users=["ghost@example.com"]),
        ),
    )


def _unknown_group(c: Ctx) -> Path:
    return c.write_source(
        {"ok.md": _text("ok"), "finance.md": _text("for a group that does not exist")},
        _manifest(
            _doc("ok.md", users=[c.users.alice_email]),
            _doc("finance.md", groups=["Finance"]),
        ),
    )


def _entry_without_file(c: Ctx) -> Path:
    return c.write_source(
        {"ok.md": _text("ok")},
        _manifest(
            _doc("ok.md", users=[c.users.alice_email]),
            _doc("gone.md", users=[c.users.alice_email]),
        ),
    )


def _missing_source_folder(c: Ctx) -> Path:
    return c.source_dir.parent / "no-such-folder"


def _unparseable_manifest(c: Ctx) -> Path:
    return c.write_source({"ok.md": _text("ok")}, "version: 1\ndocuments: [\n  - path: ok.md\n")


def _absent_manifest(c: Ctx) -> Path:
    return c.write_source({"ok.md": _text("ok")}, None)


def _unparseable_file(c: Ctx) -> Path:
    """A good PDF is synced first; the checked sync sees a corrupt new version of it."""
    manifest = _manifest(
        _doc("ok.md", users=[c.users.alice_email]),
        _doc("report.pdf", users=[c.users.alice_email]),
    )
    root = c.write_source({"ok.md": _text("ok"), "report.pdf": _text_pdf()}, manifest)
    first = c.run_sync(root)
    assert first.aborted is None and first.added == 2, "the first sync must store both files"
    return c.write_source({"report.pdf": _CORRUPT_PDF}, manifest)


def _failed_document_change(c: Ctx) -> Path:
    """Both files are synced, then both change; the store write for one of them fails."""
    from rag.ingestion.sql_store import SqlIngestionStore

    assert c.monkeypatch is not None
    manifest = _manifest(
        _doc("ok.md", users=[c.users.alice_email]),
        _doc("fail.md", users=[c.users.bob_email]),
    )
    root = c.write_source({"ok.md": _text("ok"), "fail.md": _text("fail")}, manifest)
    first = c.run_sync(root)
    assert first.aborted is None and first.added == 2, "the first sync must store both files"
    _fail_write_for(c.monkeypatch, SqlIngestionStore, "fail.md")
    return c.write_source(
        {"ok.md": _text("ok, edited"), "fail.md": _text("fail, edited")}, manifest
    )


REPORT_CASES: list[ReportCase] = [
    ReportCase(
        "unsupported-type", _unsupported_type, Issue("photo.png", SkipReason.UNSUPPORTED_TYPE)
    ),
    ReportCase("no-text", _no_text, Issue("empty.txt", SkipReason.NO_TEXT)),
    ReportCase(
        "no-manifest-entry", _no_manifest_entry, Issue("orphan.md", SkipReason.NO_MANIFEST_ENTRY)
    ),
    ReportCase("unreadable-entry", _unreadable_entry, Issue("bad.md", SkipReason.UNREADABLE_ENTRY)),
    ReportCase(
        "unknown-user",
        _unknown_user,
        Issue("ghost.md", SkipReason.UNKNOWN_USER, "ghost@example.com"),
    ),
    ReportCase(
        "unknown-group",
        _unknown_group,
        Issue("finance.md", SkipReason.UNKNOWN_GROUP, "Finance"),
    ),
    ReportCase(
        "manifest-entry-without-file",
        _entry_without_file,
        Issue("gone.md", SkipReason.ENTRY_WITHOUT_FILE),
    ),
    ReportCase("missing-source-folder", _missing_source_folder, aborted=SkipReason.SOURCE_MISSING),
    ReportCase("unparseable-manifest", _unparseable_manifest, aborted=SkipReason.MANIFEST_UNUSABLE),
    ReportCase("absent-manifest", _absent_manifest, aborted=SkipReason.MANIFEST_UNUSABLE),
    # US3 (T028): unparseable file, failed document change (FR-035).
    ReportCase("unparseable-file", _unparseable_file, Issue("report.pdf", SkipReason.UNPARSEABLE)),
    ReportCase(
        "failed-document-change",
        _failed_document_change,
        Issue("fail.md", SkipReason.CHANGE_FAILED),
    ),
    # US5 (T036) appends: no or unknown target table, unknown row owner.
]


@pytest.mark.parametrize("case", REPORT_CASES, ids=[c.id for c in REPORT_CASES])
@pytest.mark.spec("002", "FR-059")
def test_sync_report_names_every_skip_and_abort_with_reason(
    case: ReportCase,
    ingest_users: IngestUsers,
    write_source: WriteSource,
    source_dir: Path,
    run_sync: RunSync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = case.setup(Ctx(write_source, source_dir, ingest_users, run_sync, monkeypatch))

    report = run_sync(root)

    if case.aborted is not None:
        assert report.aborted == case.aborted
        return
    assert case.issue is not None
    assert report.aborted is None
    assert [i for i in report.issues if i.path == case.issue.path] == [case.issue]
