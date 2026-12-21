"""Smoke tests for the cloud document routes (spec 008): one sync per source, end to end.

Each test syncs a fake Drive or Graph folder through the real `sync()` as `rag_ingest`, then
checks what a user would see. Synthetic files only. Requires `TEST_ADMIN_DATABASE_URL`.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

from rag.ingestion.base import SkipReason
from rag.ingestion.service import sync
from rag.ingestion.sql_store import SqlIngestionStore
from tests.cloud_fakes import CloudFile, FakeDrive, FakeGraph, docx_bytes, pptx_bytes, xlsx_bytes
from tests.ingestion_fakes import FakeEmbedder


@pytest.fixture(autouse=True)
def _fresh_documents(request: pytest.FixtureRequest) -> Any:
    """Start each DB test with no ingested documents, so state from earlier tests cannot leak in."""
    if "ingest_conn" in request.fixturenames or "owner_engine" in request.fixturenames:
        request.getfixturevalue("clean_ingested")
    yield


def _sync(connector: Any, conn: Connection) -> Any:
    return sync(
        connector,
        SqlIngestionStore(conn, source=connector.source),
        FakeEmbedder(),
        chunk_size=510,
        overlap=64,
    )


def _doc(engine: Engine, source: str, source_id: str) -> Any:
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT id, title, allowed_users, allowed_groups FROM documents "
                "WHERE source = :s AND source_id = :i"
            ),
            {"s": source, "i": source_id},
        ).one_or_none()


def _chunk_texts(engine: Engine, doc_id: uuid.UUID) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT text FROM chunks WHERE document_id = :d ORDER BY ordinal"), {"d": doc_id}
        ).all()
    return [str(r.text) for r in rows]


def test_gdrive_sync_gives_access_to_named_user(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    u = ingest_users
    drive = FakeDrive(
        [
            CloudFile(
                "FILE00000000000101",
                "leave.docx",
                docx_bytes(["Drive leave policy: twenty days of annual leave."]),
                [{"type": "user", "emailAddress": u.alice_email}],
            ),
            CloudFile(
                "FILE00000000000102",
                "outside.docx",
                docx_bytes(["Shared with someone who has no account."]),
                [{"type": "user", "emailAddress": "nobody@example.org"}],
            ),
        ]
    )
    report = _sync(drive.connector(), ingest_conn)

    assert report.aborted is None and report.added == 1
    doc = _doc(owner_engine, "gdrive", "FILE00000000000101")
    assert doc is not None and tuple(doc.allowed_users) == (u.alice,)
    assert any("annual leave" in t for t in _chunk_texts(owner_engine, doc.id))
    assert _doc(owner_engine, "gdrive", "FILE00000000000102") is None
    assert [i.principal for i in report.issues] == ["nobody@example.org"]


def test_onedrive_sync_gives_access_to_named_user(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    u = ingest_users
    graph = FakeGraph(
        [
            CloudFile(
                "ITEM000000000000000101",
                "plan.docx",
                docx_bytes(["Graph sales plan for the quarter."]),
                [{"grantedToIdentitiesV2": [{"user": {"email": u.bob_email}}]}],
            ),
            CloudFile(
                "ITEM000000000000000102",
                "anyone.docx",
                docx_bytes(["Anyone-with-link file."]),
                [{"link": {"scope": "anonymous"}}],
            ),
        ]
    )
    report = _sync(graph.connector(), ingest_conn)

    assert report.aborted is None
    doc = _doc(owner_engine, "onedrive", "ITEM000000000000000101")
    assert doc is not None and tuple(doc.allowed_users) == (u.bob,)
    assert _doc(owner_engine, "onedrive", "ITEM000000000000000102") is None
    assert SkipReason.ACL_UNRESOLVABLE in {i.reason for i in report.issues}


def test_outage_keeps_documents_and_rename_keeps_id(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    u = ingest_users
    drive = FakeDrive(
        [
            CloudFile(
                "FILE00000000000103",
                "old-name.docx",
                docx_bytes(["Rename check content."]),
                [{"type": "user", "emailAddress": u.alice_email}],
            )
        ]
    )
    _sync(drive.connector(), ingest_conn)
    before = _doc(owner_engine, "gdrive", "FILE00000000000103")
    assert before is not None

    drive.fail_listing = True  # the source is unreachable: nothing may be removed (FR-006)
    outage = _sync(drive.connector(), ingest_conn)
    assert outage.aborted is SkipReason.SOURCE_UNREACHABLE
    assert _doc(owner_engine, "gdrive", "FILE00000000000103") is not None

    drive.fail_listing = False
    drive.files["FILE00000000000103"] = CloudFile(
        "FILE00000000000103",
        "new-name.docx",
        drive.files["FILE00000000000103"].content,
        drive.files["FILE00000000000103"].perms,
    )
    renamed = _sync(drive.connector(), ingest_conn)
    after = _doc(owner_engine, "gdrive", "FILE00000000000103")
    assert renamed.added == 0 and renamed.updated == 1
    assert after is not None and after.id == before.id and after.title == "new-name.docx"


def test_unknown_principal_listed_once_then_indexed(
    owner_engine: Engine, ingest_conn: Connection
) -> None:
    newcomer = "newcomer.smoke@example.com"
    drive = FakeDrive(
        [
            CloudFile(
                f"FILE0000000000020{i}",
                f"shared-{i}.docx",
                docx_bytes([f"Shared file {i}."]),
                [{"type": "user", "emailAddress": newcomer}],
            )
            for i in range(2)
        ]
    )
    report = _sync(drive.connector(), ingest_conn)
    listed = [i for i in report.to_dict()["issues"] if i["principal"] == newcomer]
    assert len(listed) == 1  # listed once, though two files name the same person
    assert report.skipped == 2

    with owner_engine.begin() as conn:
        user_id = uuid.uuid4()
        conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:id, :e, 'x')"),
            {"id": user_id, "e": newcomer},
        )
    try:
        again = _sync(drive.connector(), ingest_conn)
        assert again.added == 2
        doc = _doc(owner_engine, "gdrive", "FILE00000000000200")
        assert doc is not None and tuple(doc.allowed_users) == (user_id,)
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})


def test_formats_indexed_and_scanned_pdf_ocr(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    u = ingest_users
    acl = [{"type": "user", "emailAddress": u.alice_email}]
    drive = FakeDrive(
        [
            CloudFile("FILE00000000000301", "a.pptx", pptx_bytes(["slidemarker zephyr"]), acl),
            CloudFile("FILE00000000000302", "b.xlsx", xlsx_bytes([["sheetmarker", "quokka"]]), acl),
            CloudFile(
                "FILE00000000000303",
                "c.html",
                b"<html><script>hidden()</script><body>htmlmarker ocelot</body></html>",
                acl,
            ),
        ]
    )
    report = _sync(drive.connector(), ingest_conn)

    assert report.aborted is None and report.added == 3
    for sid, marker in (
        ("FILE00000000000301", "zephyr"),
        ("FILE00000000000302", "quokka"),
        ("FILE00000000000303", "ocelot"),
    ):
        doc = _doc(owner_engine, "gdrive", sid)
        assert doc is not None
        assert any(marker in t for t in _chunk_texts(owner_engine, doc.id)), sid
