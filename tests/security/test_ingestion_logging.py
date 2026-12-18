"""Ingestion never leaks document text, leave-record notes or canaries (spec 002, FR-041).

Every channel an operator can see is captured and searched for distinctive synthetic
markers: stdout/stderr at the file-descriptor level (structlog's JSON lines go to stdout),
stdlib log records of the `rag` loggers and anything at WARNING or above, and the sync
report (`to_dict()` as JSON, and its repr). Cases: a normal sync, a document change whose DB
write fails with an error that carries the text in its message and bound parameters, a
table load that fails the same way, unknown principals (only the principal is named), and
the CLI turning any exception into its class name alone.
"""

import importlib
import json
import logging
import uuid
from collections.abc import Callable, Iterator
from typing import Any, NoReturn

import pytest
import structlog
from sqlalchemy.exc import DBAPIError, IntegrityError, StatementError

from rag.ingestion.base import DocumentChange, Issue, SkipReason, SyncReport, TableLoad
from rag.shared.logging import configure_logging
from tests.conftest import IngestUsers, WriteSource

# Synthetic secrets: distinctive enough that any appearance in output is a leak.
DOC_CANARY = "CANARY-TESTLOG-7Q2X9K4M"
DOC_SENTENCE = "Zephyrine quokkas audit the moonlit ledger beneath platform nineteen."
DOC_WORDS = ("Zephyrine", "quokkas", "moonlit")
HR_SENTENCE = "Marzipan glaciers negotiate holiday carryover with the vexillology committee."
HR_WORDS = ("Marzipan", "glaciers", "vexillology")
NOTE_CANARY = "CANARY-NOTELOG-3H8V1P0R"
NOTE_SENTENCE = "Ostrich dentistry appointment rescheduled twice"
NOTE_WORDS = ("Ostrich", "dentistry")

SECRETS = (
    DOC_CANARY,
    DOC_SENTENCE,
    *DOC_WORDS,
    HR_SENTENCE,
    *HR_WORDS,
    NOTE_CANARY,
    NOTE_SENTENCE,
    *NOTE_WORDS,
)

PRIVATE_PATH = "private/alice.md"
HR_PATH = "hr/policy.txt"
TABLE_PATH = "tables/leave_records.csv"

# Small chunks so the store sees fragments of the text, not only the whole document.
CHUNK_SIZE = 8
OVERLAP = 2


def _private_doc() -> str:
    return (
        f"# Private notes\n\nThis note belongs to its owner. {DOC_SENTENCE}\n"
        f"Owner token: {DOC_CANARY}\nNothing else of interest is written here.\n"
    )


def _hr_doc() -> str:
    return f"Leave policy for the HR group.\n{HR_SENTENCE}\nAsk your manager first.\n"


def _documents_manifest(users: IngestUsers) -> dict[str, Any]:
    return {
        "version": 1,
        "documents": [
            {"path": PRIVATE_PATH, "users": [users.alice_email], "groups": []},
            {"path": HR_PATH, "users": [], "groups": [users.hr_name]},
        ],
    }


def _assert_no_secrets(channels: dict[str, str]) -> None:
    for channel, content in channels.items():
        for secret in SECRETS:
            assert secret not in content, f"{secret!r} leaked into {channel}"


def _channels(
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    report: SyncReport | None = None,
) -> dict[str, str]:
    out, err = capfd.readouterr()
    channels = {"stdout": out, "stderr": err, "stdlib logs": caplog.text}
    if report is not None:
        channels["report JSON"] = json.dumps(report.to_dict())
        channels["report repr"] = repr(report)
    return channels


def _db_errors() -> list[BaseException]:
    """SQLAlchemy errors whose message, statement and bound parameters carry the secrets,
    as a real failed INSERT of the chunk text or note would."""
    params = {"text": DOC_SENTENCE, "note": f"{NOTE_SENTENCE} {NOTE_CANARY}", "c": DOC_CANARY}
    stmt = "INSERT INTO chunks (text) VALUES (%(text)s) -- " + DOC_CANARY
    orig = Exception(f"value too long: {DOC_SENTENCE} {DOC_CANARY} {NOTE_CANARY}")
    return [
        StatementError(f"bad value {DOC_CANARY} {NOTE_CANARY}", stmt, params, orig),
        DBAPIError(stmt, params, orig),
        IntegrityError(stmt, params, orig),
    ]


DB_ERROR_IDS = ["StatementError", "DBAPIError", "IntegrityError"]


@pytest.fixture
def captured_logs(
    capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> Iterator[None]:
    """structlog configured as in production but at DEBUG (so debug lines are searched too),
    writing to the captured stdout; `rag.*` stdlib loggers captured at DEBUG."""
    configure_logging("DEBUG")
    caplog.set_level(logging.DEBUG, logger="rag")
    yield
    # Don't leave structlog bound to this test's (soon closed) capture stream.
    structlog.configure(logger_factory=structlog.PrintLoggerFactory())


@pytest.mark.spec("002", "FR-041")
def test_logs_and_report_never_contain_document_text_or_canaries(
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: Callable[..., Any],
    captured_logs: None,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = write_source(
        {PRIVATE_PATH: _private_doc(), HR_PATH: _hr_doc()}, _documents_manifest(ingest_users)
    )

    report = run_sync(root, chunk_size=CHUNK_SIZE, overlap=OVERLAP)

    assert report.aborted is None
    assert report.added == 2
    _assert_no_secrets(_channels(capfd, caplog, report))


@pytest.mark.parametrize("error", _db_errors(), ids=DB_ERROR_IDS)
@pytest.mark.spec("002", "FR-041")
def test_failed_document_write_reports_only_the_path_and_reason(
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: Callable[..., Any],
    captured_logs: None,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    from rag.ingestion.sql_store import SqlIngestionStore

    assert DOC_CANARY in str(error)  # the error itself would leak if stringified
    original = SqlIngestionStore.write_document

    def failing_write(self: Any, change: DocumentChange) -> None:
        if change.source_id == PRIVATE_PATH:
            raise error
        original(self, change)

    monkeypatch.setattr(SqlIngestionStore, "write_document", failing_write)
    root = write_source(
        {PRIVATE_PATH: _private_doc(), HR_PATH: _hr_doc()}, _documents_manifest(ingest_users)
    )

    report = run_sync(root, chunk_size=CHUNK_SIZE, overlap=OVERLAP)

    assert report.aborted is None
    assert report.added == 1  # the other document is still stored
    assert Issue(PRIVATE_PATH, SkipReason.CHANGE_FAILED) in report.issues
    _assert_no_secrets(_channels(capfd, caplog, report))


@pytest.mark.parametrize(
    ("kind", "principal"),
    [("users", "ghost-user@example.com"), ("groups", "Ghost Group")],
    ids=["unknown-user", "unknown-group"],
)
@pytest.mark.spec("002", "FR-041")
def test_unknown_principal_issue_names_principal_but_no_document_text(
    write_source: WriteSource,
    run_sync: Callable[..., Any],
    captured_logs: None,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    kind: str,
    principal: str,
) -> None:
    entry: dict[str, Any] = {"path": PRIVATE_PATH, "users": [], "groups": []}
    entry[kind] = [principal]
    root = write_source({PRIVATE_PATH: _private_doc()}, {"version": 1, "documents": [entry]})

    report = run_sync(root, chunk_size=CHUNK_SIZE, overlap=OVERLAP)

    reason = SkipReason.UNKNOWN_USER if kind == "users" else SkipReason.UNKNOWN_GROUP
    assert Issue(PRIVATE_PATH, reason, principal) in report.issues
    channels = _channels(capfd, caplog, report)
    assert principal in channels["report JSON"]
    _assert_no_secrets(channels)


def _leave_csv(users: IngestUsers) -> str:
    return (
        "owner_email,leave_type,start_date,end_date,days,note\n"
        f"{users.alice_email},annual,2026-07-06,2026-07-07,2,{NOTE_SENTENCE} {NOTE_CANARY}\n"
        f"{users.bob_email},sick,2026-08-03,2026-08-03,1,{NOTE_SENTENCE}\n"
    )


def _table_manifest(users: IngestUsers) -> dict[str, Any]:
    manifest = _documents_manifest(users)
    manifest["tables"] = [{"path": TABLE_PATH, "table": "leave_records"}]
    return manifest


@pytest.mark.spec("002", "FR-041")
def test_leave_record_notes_never_reach_logs_or_report(
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: Callable[..., Any],
    captured_logs: None,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = write_source(
        {PRIVATE_PATH: _private_doc(), HR_PATH: _hr_doc(), TABLE_PATH: _leave_csv(ingest_users)},
        _table_manifest(ingest_users),
    )

    report = run_sync(root, chunk_size=CHUNK_SIZE, overlap=OVERLAP)

    assert report.aborted is None
    _assert_no_secrets(_channels(capfd, caplog, report))


@pytest.mark.parametrize("error", _db_errors(), ids=DB_ERROR_IDS)
@pytest.mark.spec("002", "FR-041")
def test_failed_table_load_never_leaks_notes(
    ingest_users: IngestUsers,
    write_source: WriteSource,
    run_sync: Callable[..., Any],
    captured_logs: None,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    from rag.ingestion.sql_store import SqlIngestionStore

    assert NOTE_CANARY in str(error)

    def failing_load(self: Any, load: TableLoad) -> None:
        raise error

    monkeypatch.setattr(SqlIngestionStore, "load_table", failing_load)
    root = write_source(
        {PRIVATE_PATH: _private_doc(), HR_PATH: _hr_doc(), TABLE_PATH: _leave_csv(ingest_users)},
        _table_manifest(ingest_users),
    )

    report = run_sync(root, chunk_size=CHUNK_SIZE, overlap=OVERLAP)

    assert report.aborted is None
    assert report.added == 2  # a failed table load does not stop the documents
    _assert_no_secrets(_channels(capfd, caplog, report))


class CanaryCarryingError(Exception):
    pass


class CanaryCarryingBaseError(BaseException):
    pass


def _cli_errors() -> list[BaseException]:
    text = f"{DOC_SENTENCE} {DOC_CANARY} {NOTE_CANARY}"
    return [
        CanaryCarryingError(text),
        CanaryCarryingBaseError(text),
        *_db_errors(),
    ]


@pytest.mark.parametrize(
    "error",
    _cli_errors(),
    ids=["Exception", "BaseException", *DB_ERROR_IDS],
)
@pytest.mark.spec("002", "FR-041")
def test_cli_prints_only_the_exception_class_name(
    captured_logs: None,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    cli = importlib.import_module("rag.ingestion.__main__")
    service = importlib.import_module("rag.ingestion.service")
    package = importlib.import_module("rag.ingestion")

    def failing_run_sync(*args: object, **kwargs: object) -> NoReturn:
        raise error

    # Wherever `main` looks `run_sync` up, it gets the failing one.
    for module in (cli, service, package):
        monkeypatch.setattr(module, "run_sync", failing_run_sync, raising=False)
    # A syntactically valid ingest URL, so settings load; it is never connected to.
    monkeypatch.setenv(
        "INGEST_DATABASE_URL", f"postgresql://rag_ingest:unused@127.0.0.1:1/{uuid.uuid4().hex}"
    )

    try:
        code = cli.main(["sync"])
    except BaseException as exc:  # noqa: BLE001 - the CLI must catch everything itself
        pytest.fail(f"main() let {type(exc).__name__} escape instead of reporting it")

    channels = _channels(capfd, caplog)
    assert code == 1
    assert channels["stderr"].strip() == type(error).__name__
    _assert_no_secrets(channels)
