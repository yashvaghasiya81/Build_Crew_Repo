"""Ingestion entry point: `sync()` one source folder into the database (spec 002).

For each file, in this order:
1. Resolve its manifest entry. No entry, an unreadable entry or an unknown principal
   fails closed: nothing from the file stays stored, whatever the file contains
   (FR-028, FR-029).
2. Unchanged content and ACL: nothing to do (FR-021).
3. Parse, chunk and embed *before* any transaction opens.
4. Write the document in one transaction with its `acl_version` bump (`sql_store`).

Every problem becomes an `Issue` with a `SkipReason` code. Exception messages are never
logged or reported: database and parser errors can quote document text, notes or
canaries (FR-041).
"""

import hashlib
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from rag.ingestion.base import (
    Chunk,
    Connector,
    DocumentChange,
    DocumentEntry,
    FileKind,
    IngestionStore,
    Issue,
    Manifest,
    ManifestUnusable,
    SkipReason,
    SourceFile,
    SourceMissing,
    StoredDocument,
    SyncRefused,
    SyncReport,
    TableLoad,
)
from rag.ingestion.chunk import chunk_text
from rag.ingestion.local_connector import DEFAULT_MANIFEST, LocalConnector
from rag.ingestion.parse import ParseError, extract_text
from rag.ingestion.settings import IngestSettings
from rag.ingestion.sql_store import SqlIngestionStore
from rag.ingestion.tables import TableRejected, parse_rows, table_spec
from rag.shared.db import normalize_url
from rag.shared.embeddings import Embedder, get_embedder
from rag.shared.logging import configure_logging, get_logger
from rag.shared.settings import REPO_ROOT

log = get_logger("rag.ingestion")

SOURCES_CONFIG = REPO_ROOT / "configs" / "sources.yaml"
RAG_CONFIG = REPO_ROOT / "configs" / "rag_config.yaml"
CANARY_REGISTER = REPO_ROOT / "data" / "processed" / "canaries.json"


def is_inside(path: Path, root: Path) -> bool:
    return Path(path).resolve().is_relative_to(Path(root).resolve())


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Acl:
    """A resolved access list, or the first reason it can't be resolved."""

    def __init__(
        self,
        entry: DocumentEntry,
        users: Mapping[str, Any],
        groups: Mapping[str, Any],
    ) -> None:
        self.issue: tuple[SkipReason, str] | None = None
        for email in entry.users:
            if email not in users:
                self.issue = (SkipReason.UNKNOWN_USER, email)
                break
        else:
            for name in entry.groups:
                if name not in groups:
                    self.issue = (SkipReason.UNKNOWN_GROUP, name)
                    break
        self.users = tuple(sorted({users[e] for e in entry.users if e in users}, key=str))
        self.groups = tuple(sorted({groups[g] for g in entry.groups if g in groups}, key=str))

    def same_as(self, stored: StoredDocument) -> bool:
        return set(self.users) == set(stored.allowed_users) and set(self.groups) == set(
            stored.allowed_groups
        )


class _Run:
    def __init__(
        self,
        connector: Connector,
        store: IngestionStore,
        embedder: Embedder,
        chunk_size: int,
        overlap: int,
    ) -> None:
        self.connector = connector
        self.store = store
        self.embedder = embedder
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.report = SyncReport()

    # -- helpers ----------------------------------------------------------------------

    def issue(self, path: str, reason: SkipReason, principal: str | None = None) -> None:
        self.report.issues.append(Issue(path, reason, principal))
        log.info("ingestion.issue", path=path, reason=reason.value)

    def attempt(self, path: str, action: Callable[[], None]) -> bool:
        """Run one store transaction; on any failure report CHANGE_FAILED, never the error."""
        try:
            action()
        except Exception as exc:  # noqa: BLE001 - reported as a code, message dropped
            log.warning("ingestion.change_failed", path=path, error=type(exc).__name__)
            self.issue(path, SkipReason.CHANGE_FAILED)
            return False
        return True

    def reject(
        self,
        path: str,
        reason: SkipReason,
        stored: StoredDocument | None,
        *,
        principal: str | None = None,
    ) -> None:
        """Fail closed: report the file, and remove anything an earlier sync stored."""
        self.issue(path, reason, principal)
        self.report.skipped += 1
        if stored is not None and self.attempt(path, lambda: self.store.delete_document(path)):
            self.report.deleted += 1

    # -- one document -----------------------------------------------------------------

    def document(
        self,
        file: SourceFile,
        manifest: Manifest,
        stored: StoredDocument | None,
        users: Mapping[str, Any],
        groups: Mapping[str, Any],
    ) -> None:
        path = file.path
        if path in manifest.unreadable:
            self.reject(path, SkipReason.UNREADABLE_ENTRY, stored)
            return
        entry = manifest.documents.get(path)
        if entry is None:
            self.reject(path, SkipReason.NO_MANIFEST_ENTRY, stored)
            return
        acl = _Acl(entry, users, groups)
        if acl.issue is not None:
            reason, principal = acl.issue
            self.reject(path, reason, stored, principal=principal)
            return

        acl_changed = stored is not None and not acl.same_as(stored)
        try:
            data = self.connector.read_bytes(file)
        except OSError:
            self.content_failed(path, SkipReason.UNPARSEABLE, stored, acl, acl_changed)
            return
        digest = content_hash(data)
        if stored is not None and stored.content_hash == digest:
            if not acl_changed:
                self.report.unchanged += 1
            elif self.attempt(path, lambda: self.store.update_acl(path, acl.users, acl.groups)):
                self.report.updated += 1
            return

        try:
            extracted = extract_text(path, data)
        except ParseError:
            self.content_failed(path, SkipReason.UNPARSEABLE, stored, acl, acl_changed)
            return
        try:
            texts = chunk_text(
                extracted, self.embedder, chunk_size=self.chunk_size, overlap=self.overlap
            )
        except Exception as exc:  # noqa: BLE001 - reported as a code, message dropped
            log.warning("ingestion.chunk_failed", path=path, error=type(exc).__name__)
            self.content_failed(path, SkipReason.CHANGE_FAILED, stored, acl, acl_changed)
            return
        if not texts:
            self.reject(path, SkipReason.NO_TEXT, stored)
            return
        try:
            vectors = self.embedder.embed(texts)
        except Exception as exc:  # noqa: BLE001 - reported as a code, message dropped
            log.warning("ingestion.embed_failed", path=path, error=type(exc).__name__)
            self.content_failed(path, SkipReason.CHANGE_FAILED, stored, acl, acl_changed)
            return

        change = DocumentChange(
            source_id=path,
            title=PurePosixPath(path).name,
            content_hash=digest,
            allowed_users=acl.users,
            allowed_groups=acl.groups,
            chunks=tuple(
                Chunk(i, t, v) for i, (t, v) in enumerate(zip(texts, vectors, strict=True))
            ),
        )
        if self.attempt(path, lambda: self.store.write_document(change)):
            if stored is None:
                self.report.added += 1
            else:
                self.report.updated += 1
        else:
            self.report.skipped += 1

    def content_failed(
        self,
        path: str,
        reason: SkipReason,
        stored: StoredDocument | None,
        acl: _Acl,
        acl_changed: bool,
    ) -> None:
        """New content can't be used. A new file is skipped; a stored one keeps its chunk
        text and embeddings, but an access change still applies (FR-015, FR-030).
        Counted as `updated` only if that access change committed, else `skipped`."""
        self.issue(path, reason)
        if (
            stored is not None
            and acl_changed
            and self.attempt(path, lambda: self.store.update_acl(path, acl.users, acl.groups))
        ):
            self.report.updated += 1
        else:
            self.report.skipped += 1

    # -- one table source file (US5) -------------------------------------------------

    def table(self, file: SourceFile, manifest: Manifest, loaded: Mapping[str, str]) -> None:
        """Load a table source file in one transaction, or keep the previous rows."""
        path = file.path
        entry = manifest.tables.get(path)
        if entry is None:
            reason = (
                SkipReason.UNREADABLE_ENTRY
                if path in manifest.unreadable
                else SkipReason.NO_MANIFEST_ENTRY
            )
            self.issue(path, reason)
            self.report.skipped += 1
            return
        try:
            spec = table_spec(entry.table)
            data = self.connector.read_bytes(file)
            digest = content_hash(data)
            if loaded.get(path) == digest:
                self.report.unchanged += 1
                return
            rows = parse_rows(spec, data, self.store.resolve_users)
        except TableRejected as rejected:
            self.issue(path, rejected.reason)
            self.report.skipped += 1
            return
        except OSError:
            self.issue(path, SkipReason.UNPARSEABLE)
            self.report.skipped += 1
            return
        load = TableLoad(source_id=path, table=spec.name, content_hash=digest, rows=rows)
        if self.attempt(path, partial(self.store.load_table, load)):
            if path in loaded:
                self.report.updated += 1
            else:
                self.report.added += 1
        else:
            self.report.skipped += 1

    # -- the whole sync ---------------------------------------------------------------

    def run(self) -> SyncReport:
        try:
            files = self.connector.list_files()
        except SourceMissing:
            return self.abort(SkipReason.SOURCE_MISSING)
        try:
            manifest = self.connector.read_manifest()
        except ManifestUnusable:
            return self.abort(SkipReason.MANIFEST_UNUSABLE)

        stored = self.store.current_documents()
        loaded_tables = self.store.table_sources()
        entries = manifest.documents.values()
        users = self.store.resolve_users(sorted({e for d in entries for e in d.users}))
        groups = self.store.resolve_groups(sorted({g for d in entries for g in d.groups}))

        listed = {f.path for f in files}
        for file in files:
            if file.kind is FileKind.UNSUPPORTED:
                self.issue(file.path, SkipReason.UNSUPPORTED_TYPE)
                self.report.skipped += 1
                old = stored.get(file.path)
                if old is not None and self.attempt(
                    file.path, partial(self.store.delete_document, file.path)
                ):
                    self.report.deleted += 1
            elif file.kind is FileKind.DOCUMENT:
                self.document(file, manifest, stored.get(file.path), users, groups)
            elif file.kind is FileKind.TABLE:
                self.table(file, manifest, loaded_tables)

        for source_id in sorted(set(stored) - listed):
            if self.attempt(source_id, partial(self.store.delete_document, source_id)):
                self.report.deleted += 1

        table_files = {f.path for f in files if f.kind is FileKind.TABLE}
        for source_id in sorted(set(loaded_tables) - table_files):
            if self.attempt(source_id, partial(self.store.remove_table_source, source_id)):
                self.report.deleted += 1

        for path in sorted((set(manifest.documents) | set(manifest.tables)) - listed):
            self.issue(path, SkipReason.ENTRY_WITHOUT_FILE)
        for path in sorted(manifest.unreadable - listed):
            self.issue(path, SkipReason.UNREADABLE_ENTRY)

        log.info(
            "ingestion.sync_done",
            **{k: v for k, v in self.report.to_dict().items() if k != "issues"},
        )
        return self.report

    def abort(self, reason: SkipReason) -> SyncReport:
        self.report.aborted = reason
        log.warning("ingestion.sync_aborted", reason=reason.value)
        return self.report


def sync(
    connector: Connector,
    store: IngestionStore,
    embedder: Embedder,
    *,
    chunk_size: int,
    overlap: int,
    register_path: Path | None = None,
) -> SyncReport:
    """Bring the database in line with the source folder. Raises `SyncRefused` if another
    sync or a membership writer holds the lock; nothing is changed then."""
    if register_path is not None and is_inside(register_path, connector.root):
        report = SyncReport(aborted=SkipReason.REGISTER_IN_SOURCE)
        log.warning("ingestion.sync_aborted", reason=SkipReason.REGISTER_IN_SOURCE.value)
        return report
    with store.lock() as got:
        if not got:
            raise SyncRefused("another sync is running")
        return _Run(connector, store, embedder, chunk_size, overlap).run()


def _yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        loaded: dict[str, Any] = yaml.safe_load(f)
    return loaded


def run_sync(settings: IngestSettings | None = None) -> SyncReport:
    """Production wiring: `rag_ingest` connection, local connector, shared embedder.

    Reads only `IngestSettings` and the non-secret YAML configs; the shared `Settings`
    (and with it `JWT_SECRET`) is never loaded in the sync process.
    """
    settings = settings or IngestSettings()  # type: ignore[call-arg]
    configure_logging()
    local = _yaml(SOURCES_CONFIG)["connectors"]["local"]
    chunking = _yaml(RAG_CONFIG)["chunking"]
    connector = LocalConnector(REPO_ROOT / local["root"], local.get("manifest", DEFAULT_MANIFEST))
    engine = create_engine(
        normalize_url(settings.ingest_database_url.get_secret_value()),
        hide_parameters=True,
        echo=False,
        poolclass=NullPool,
    )
    try:
        with engine.connect() as conn:
            return sync(
                connector,
                SqlIngestionStore(conn),
                get_embedder(),
                chunk_size=int(chunking["size"]),
                overlap=int(chunking["overlap"]),
                register_path=CANARY_REGISTER,
            )
    finally:
        engine.dispose()
