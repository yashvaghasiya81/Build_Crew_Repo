"""Security tests for cloud document sources (spec 008).

Each test syncs fake Google Drive or Microsoft Graph folders through the real `sync()` as
`rag_ingest`, then checks the database as the owner. Only synthetic files are used. Spec
008's security table covers invariants 1, 2, 3 and 6; the rest are fail-closed and leak checks.
"""

import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from sqlalchemy import Connection, Engine, text

from rag.ingestion.base import SkipReason
from rag.ingestion.errors import ParseError
from rag.ingestion.parse import extract_text
from rag.ingestion.service import sync
from rag.ingestion.settings import SourceCredentials
from rag.ingestion.sql_store import SqlIngestionStore
from tests.cloud_fakes import (
    CloudFile,
    FakeDrive,
    FakeGraph,
    docx_bytes,
    xxe_docx,
    zip_bomb_docx,
)
from tests.ingestion_fakes import FakeEmbedder

CANARY = "CANARY-SPEC008-7f3a9c21"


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


def _document(engine: Engine, source: str, source_id: str) -> Any:
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT id, title, allowed_users, allowed_groups FROM documents "
                "WHERE source = :s AND source_id = :i"
            ),
            {"s": source, "i": source_id},
        ).one_or_none()


def _chunk_acls(engine: Engine, doc_id: uuid.UUID) -> set[tuple[tuple[Any, ...], tuple[Any, ...]]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT allowed_users, allowed_groups FROM chunks WHERE document_id = :d"),
            {"d": doc_id},
        ).all()
    return {(tuple(r.allowed_users), tuple(r.allowed_groups)) for r in rows}


def _docx_file(file_id: str, name: str, body: str, perms: list[dict[str, Any]]) -> CloudFile:
    return CloudFile(file_id, name, docx_bytes([body]), perms)


@pytest.mark.spec("008", "FR-008")
def test_access_matches_sharing_settings_only(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    """Invariants 1 and 3: a document's access is exactly the users and groups its sharing
    names, and every chunk carries the same access."""
    u = ingest_users
    drive = FakeDrive(
        [
            _docx_file(
                "FILE00000000000001",
                "hr-note.docx",
                "HR-only note about the holiday calendar.",
                [
                    {"type": "user", "emailAddress": u.alice_email.upper(), "role": "reader"},
                    {"type": "group", "displayName": u.hr_name, "role": "reader"},
                ],
            )
        ]
    )
    report = _sync(drive.connector(), ingest_conn)

    assert report.aborted is None
    doc = _document(owner_engine, "gdrive", "FILE00000000000001")
    assert doc is not None
    assert tuple(doc.allowed_users) == (u.alice,)
    assert tuple(doc.allowed_groups) == (u.hr,)
    assert _chunk_acls(owner_engine, doc.id) == {((u.alice,), (u.hr,))}


@pytest.mark.spec("008", "FR-011")
def test_group_members_from_source_ignored(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    """Invariant 1: a group grant gives the group only. Carol is in Sales, but a group grant
    must not copy the group's members into the document's access list."""
    u = ingest_users
    drive = FakeDrive(
        [
            _docx_file(
                "FILE00000000000002",
                "sales-note.docx",
                "Sales-only quarterly note.",
                [{"type": "group", "displayName": u.sales_name, "role": "reader"}],
            )
        ]
    )
    _sync(drive.connector(), ingest_conn)

    doc = _document(owner_engine, "gdrive", "FILE00000000000002")
    assert doc is not None
    assert tuple(doc.allowed_groups) == (u.sales,)
    assert tuple(doc.allowed_users) == ()  # Bob and Carol are not copied in as users


@pytest.mark.spec("008", "FR-009")
def test_public_link_file_is_not_indexed(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    """A file shared with anyone-with-the-link (Drive) or an anonymous or organization link
    (Graph) is not stored, and the report says why."""
    drive = FakeDrive(
        [
            _docx_file(
                "FILE00000000000003",
                "public.docx",
                "Public link text.",
                [{"type": "anyone", "role": "reader"}],
            )
        ]
    )
    report = _sync(drive.connector(), ingest_conn)
    assert _document(owner_engine, "gdrive", "FILE00000000000003") is None
    assert any(i.reason is SkipReason.ACL_UNRESOLVABLE for i in report.issues)

    graph = FakeGraph(
        [
            CloudFile(
                "ITEM000000000000000A",
                "anon.docx",
                docx_bytes(["Anonymous link text."]),
                [{"link": {"scope": "anonymous"}}],
            ),
            CloudFile(
                "ITEM000000000000000B",
                "org.docx",
                docx_bytes(["Organization link text."]),
                [{"link": {"scope": "organization"}}],
            ),
        ]
    )
    report = _sync(graph.connector(), ingest_conn)
    assert _document(owner_engine, "onedrive", "ITEM000000000000000A") is None
    assert _document(owner_engine, "onedrive", "ITEM000000000000000B") is None
    assert {i.reason for i in report.issues} == {SkipReason.ACL_UNRESOLVABLE}


@pytest.mark.spec("008", "FR-010")
def test_unknown_principal_fails_closed(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    """Invariants 3 and 6: a file shared with someone who is not an application user is not
    stored for anyone, even when it also names a real user. The unknown email is reported."""
    u = ingest_users
    outsider = "outside.partner@example.org"
    drive = FakeDrive(
        [
            _docx_file(
                "FILE00000000000004",
                "partner.docx",
                "Shared with an outside partner too.",
                [
                    {"type": "user", "emailAddress": u.alice_email, "role": "reader"},
                    {"type": "user", "emailAddress": outsider, "role": "reader"},
                ],
            )
        ]
    )
    report = _sync(drive.connector(), ingest_conn)

    assert _document(owner_engine, "gdrive", "FILE00000000000004") is None
    issue = [i for i in report.issues if i.principal == outsider]
    assert len(issue) == 1
    assert issue[0].reason is SkipReason.UNKNOWN_USER


@pytest.mark.spec("008", "FR-012")
def test_sharing_change_bumps_acl_version(
    owner_engine: Engine,
    ingest_conn: Connection,
    ingest_users: Any,
    acl_version: Any,
) -> None:
    """Invariant 2: a permission-only change updates the access and bumps `acl_version` for
    everyone who could read the file before or can read it after. No re-embedding."""
    u = ingest_users
    before = {u.alice: acl_version(u.alice), u.bob: acl_version(u.bob)}
    drive = FakeDrive(
        [
            _docx_file(
                "FILE00000000000005",
                "shared.docx",
                "Content that does not change.",
                [{"type": "user", "emailAddress": u.alice_email, "role": "reader"}],
            )
        ]
    )
    _sync(drive.connector(), ingest_conn)
    doc = _document(owner_engine, "gdrive", "FILE00000000000005")
    assert doc is not None
    chunks_before = _chunk_acls(owner_engine, doc.id)
    alice_after_add = acl_version(u.alice)  # the add itself bumped Alice once

    drive.files["FILE00000000000005"].perms.append(
        {"type": "user", "emailAddress": u.bob_email, "role": "reader"}
    )
    report = _sync(drive.connector(), ingest_conn)

    assert report.updated == 1 and report.added == 0
    assert acl_version(u.bob) == before[u.bob] + 1
    assert acl_version(u.alice) == alice_after_add + 1  # the sharing change bumps her again
    now = _document(owner_engine, "gdrive", "FILE00000000000005")
    assert set(now.allowed_users) == {u.alice, u.bob}
    assert _chunk_acls(owner_engine, doc.id) != chunks_before


@pytest.mark.spec("008", "FR-013")
def test_sync_leaves_other_sources_untouched(
    owner_engine: Engine, ingest_conn: Connection, ingest_users: Any
) -> None:
    """Syncing one source never changes another source's documents, including when it
    deletes its own."""
    u = ingest_users
    drive = FakeDrive(
        [
            _docx_file(
                "FILE00000000000006",
                "drive-doc.docx",
                "Drive document.",
                [{"type": "user", "emailAddress": u.alice_email, "role": "reader"}],
            )
        ]
    )
    graph = FakeGraph(
        [
            CloudFile(
                "ITEM000000000000000C",
                "graph-doc.docx",
                docx_bytes(["Graph document."]),
                [{"grantedToV2": {"user": {"email": u.bob_email}}}],
            )
        ]
    )
    _sync(drive.connector(), ingest_conn)
    _sync(graph.connector(), ingest_conn)
    graph_doc = _document(owner_engine, "onedrive", "ITEM000000000000000C")
    assert graph_doc is not None
    graph_chunks = _chunk_acls(owner_engine, graph_doc.id)

    drive.files.clear()  # the Drive folder is now empty: its document must go
    report = _sync(drive.connector(), ingest_conn)

    assert report.deleted == 1
    assert _document(owner_engine, "gdrive", "FILE00000000000006") is None
    after = _document(owner_engine, "onedrive", "ITEM000000000000000C")
    assert after is not None and after.id == graph_doc.id
    assert _chunk_acls(owner_engine, after.id) == graph_chunks


@pytest.mark.spec("008", "FR-014")
def test_parse_failure_reports_code_only(
    owner_engine: Engine, ingest_conn: Connection, capfd: pytest.CaptureFixture[str]
) -> None:
    """A file that cannot be read is reported by reason code only. Its bytes, which carry the
    canary, appear in no report and no log line."""
    broken = CloudFile(
        "FILE00000000000007",
        "broken.docx",
        b"%PDF-broken " + CANARY.encode("ascii") + b" not a zip",
        [{"type": "user", "emailAddress": "ingest-alice@example.com", "role": "reader"}],
    )
    report = _sync(FakeDrive([broken]).connector(), ingest_conn)

    assert [i.reason for i in report.issues] == [SkipReason.UNPARSEABLE]
    assert CANARY not in json.dumps(report.to_dict())
    out, err = capfd.readouterr()
    assert CANARY not in out + err


@pytest.mark.spec("008", "FR-015")
def test_hostile_office_file_rejected(tmp_path: Path) -> None:
    """A zip bomb and a file that declares an external entity are rejected before any library
    parses them: the entity's target content never appears in extracted text."""
    secret = tmp_path / "secret.txt"
    secret.write_text(CANARY, encoding="utf-8")

    with pytest.raises(ParseError):
        extract_text("bomb.docx", zip_bomb_docx())

    with pytest.raises(ParseError):
        extract_text("xxe.docx", xxe_docx(secret.as_uri()))


@pytest.mark.spec("008", "FR-020")
def test_credentials_absent_from_api_and_config() -> None:
    """Credentials are read only by the sync process: the API never imports ingestion
    settings, and no secret-looking value sits in the non-secret source config."""
    code = (
        "import sys, rag.api.main; print(any(m.startswith('rag.ingestion') for m in sys.modules))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[2],
        timeout=120,
        check=False,
    )
    assert result.stdout.strip().splitlines()[-1:] == ["False"], result.stderr[-200:]

    # The config holds only non-secret keys: no key name may look like a credential.
    config = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs" / "sources.yaml").read_text(
            encoding="utf-8"
        )
    )
    names = _key_names(config)
    for marker in ("secret", "password", "private_key", "token", "refresh", "client_id"):
        assert not any(marker in n for n in names), marker


def _key_names(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [str(k).lower() for k in node] + [n for v in node.values() for n in _key_names(v)]
    if isinstance(node, list):
        return [n for v in node for n in _key_names(v)]
    return []


@pytest.mark.spec("008", "FR-022")
def test_credentials_absent_from_logs_and_report(
    owner_engine: Engine,
    ingest_conn: Connection,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A provider refuses the client secret and echoes it back: the sync aborts, and the secret
    appears in neither the report nor the logs."""
    from rag.ingestion.connectors.onedrive import OneDriveConnector

    graph = FakeGraph([])
    graph.token_status = 401
    creds = SourceCredentials(
        onedrive_tenant_id="example-tenant",
        onedrive_client_id="example-client",
        onedrive_client_secret="FAKE-CLIENT-SECRET",  # type: ignore[arg-type]
    )
    connector = OneDriveConnector("b!DRIVE000000000000001", "/", creds)
    connector._client = httpx.Client(
        transport=httpx.MockTransport(graph.handler), follow_redirects=True
    )

    # `_sync` keeps the real `load()`, so the refused token request runs.
    report = _sync(connector, ingest_conn)

    assert report.aborted is SkipReason.SOURCE_UNREACHABLE
    assert "FAKE-CLIENT-SECRET" not in json.dumps(report.to_dict())
    out, err = capfd.readouterr()
    assert "FAKE-CLIENT-SECRET" not in out + err
