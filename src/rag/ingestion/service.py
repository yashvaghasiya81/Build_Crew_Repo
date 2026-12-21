"""Ingestion entry point: `sync()` one source into the database (spec 002, spec 008).

For each file, in this order:
1. Ask the connector who may read it (`read_acl`). A skipped grant (no manifest entry,
   public link, unresolvable identity) fails closed: nothing from the file stays stored.
2. Resolve every named email and group. An unknown one fails closed too (FR-010).
3. Unchanged content and ACL: nothing to do (FR-021). A rename only updates the title.
4. Parse, chunk and embed *before* any transaction opens.
5. Write the document in one transaction with its `acl_version` bump (`sql_store`).

Every problem becomes an `Issue` with a `SkipReason` code. Exception messages are never
logged or reported: database and parser errors can quote document text, notes or
canaries (FR-041).
"""

import hashlib
import uuid
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from rag.ingestion.base import (
    Chunk,
    Connector,
    DocumentChange,
    FileKind,
    IngestionStore,
    Issue,
    Manifest,
    ManifestUnusable,
    SkipReason,
    SourceFile,
    SourceMissing,
    SourceUnreachable,
    StoredDocument,
    SyncRefused,
    SyncReport,
    TableLoad,
)
from rag.ingestion.chunk import chunk_text
from rag.ingestion.connectors import build
from rag.ingestion.connectors.local import LocalConnector
from rag.ingestion.connectors.upload import UploadConnector
from rag.ingestion.parse import ParseError, extract_text
from rag.ingestion.settings import IngestSettings, SourceCredentials, SourcesConfig
from rag.ingestion.sql_store import SqlIngestionStore
from rag.ingestion.tables import TableRejected, parse_rows, table_spec
from rag.shared.db import TenantDatabaseUnavailable, load_passwords, login_name
from rag.shared.embeddings import Embedder, get_embedder
from rag.shared.logging import configure_logging, get_logger
from rag.shared.settings import REPO_ROOT
from rag.shared.tenancy import CUBEGLE_SLUG, is_valid_slug

log = get_logger("rag.ingestion")

SOURCES_CONFIG = REPO_ROOT / "configs" / "sources.yaml"
RAG_CONFIG = REPO_ROOT / "configs" / "rag_config.yaml"
CANARY_REGISTER = REPO_ROOT / "data" / "processed" / "canaries.json"

_EMPTY_MANIFEST = Manifest(documents={}, tables={}, unreadable=frozenset())


def is_inside(path: Path, root: Path) -> bool:
    return Path(path).resolve().is_relative_to(Path(root).resolve())


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Acl:
    """A resolved access list, or the first reason it can't be resolved.

    Emails are matched case-insensitively; group names exactly. `users`/`groups` come from
    the store, keyed the same way.
    """

    def __init__(
        self,
        emails: Sequence[str],
        group_names: Sequence[str],
        users: Mapping[str, Any],
        groups: Mapping[str, Any],
    ) -> None:
        self.issue: tuple[SkipReason, str] | None = None
        for email in emails:
            if email.lower() not in users:
                self.issue = (SkipReason.UNKNOWN_USER, email)
                break
        else:
            for name in group_names:
                if name not in groups:
                    self.issue = (SkipReason.UNKNOWN_GROUP, name)
                    break
        self.users = tuple(
            sorted({users[e.lower()] for e in emails if e.lower() in users}, key=str)
        )
        self.groups = tuple(sorted({groups[g] for g in group_names if g in groups}, key=str))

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

    def document(self, file: SourceFile, stored: StoredDocument | None) -> None:
        path = file.path
        title = file.title or PurePosixPath(path).name
        try:
            access = self.connector.read_acl(file)
        except SourceUnreachable:
            # Can't tell who may read it now: fail closed rather than keep an old grant.
            self.reject(path, SkipReason.SOURCE_UNREACHABLE, stored)
            return
        if access.skip is not None:
            self.reject(path, access.skip, stored, principal=access.principal)
            return
        users = self.store.resolve_users(access.emails)
        groups = self.store.resolve_groups(access.groups)
        acl = _Acl(access.emails, access.groups, users, groups)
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
        except SourceUnreachable:
            self.content_failed(path, SkipReason.SOURCE_UNREACHABLE, stored, acl, acl_changed)
            return
        digest = content_hash(data)
        if stored is not None and stored.content_hash == digest:
            if acl_changed:
                if self.attempt(path, lambda: self.store.update_acl(path, acl.users, acl.groups)):
                    self.report.updated += 1
            elif stored.title != title:
                if self.attempt(path, lambda: self.store.update_title(path, title)):
                    self.report.updated += 1
            else:
                self.report.unchanged += 1
            return

        try:
            # The format comes from the file's name: a cloud file's path is its id.
            extracted = extract_text(title, data)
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
            title=title,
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

    # -- one table source file (US5, local only) -------------------------------------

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
        # Load first (manifest or token), then list: a failed load changes nothing (FR-006).
        try:
            self.connector.load()
        except SourceMissing:
            return self.abort(SkipReason.SOURCE_MISSING)
        except ManifestUnusable:
            return self.abort(SkipReason.MANIFEST_UNUSABLE)
        except SourceUnreachable:
            return self.abort(SkipReason.SOURCE_UNREACHABLE)
        try:
            files = self.connector.list_files()
        except SourceMissing:
            return self.abort(SkipReason.SOURCE_MISSING)
        except SourceUnreachable:
            return self.abort(SkipReason.SOURCE_UNREACHABLE)

        local = isinstance(self.connector, LocalConnector)
        manifest = (
            self.connector.manifest
            if isinstance(self.connector, LocalConnector)
            else _EMPTY_MANIFEST
        )

        stored = self.store.current_documents()
        # Table files exist only in the local source (spec 002). Cloud sources never touch them.
        loaded_tables = self.store.table_sources() if local else {}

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
                self.document(file, stored.get(file.path))
            elif file.kind is FileKind.TABLE and local:
                self.table(file, manifest, loaded_tables)
            else:
                self.issue(file.path, SkipReason.UNSUPPORTED_TYPE)
                self.report.skipped += 1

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
            source=self.connector.source,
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
    """Bring the database in line with one source. Raises `SyncRefused` if another sync or
    a membership writer holds the lock; nothing is changed then."""
    root = getattr(connector, "root", None)
    if register_path is not None and root is not None and is_inside(register_path, root):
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


UPLOAD_SOURCE = UploadConnector.source
TENANTS_ROOT = REPO_ROOT / "data" / "tenants"


class UnknownTenant(Exception):
    """`--tenant` names no tenant (or not a valid slug): the sync stops before writing."""


def _tenant_id(engine: Any, slug: str) -> uuid.UUID:
    if not is_valid_slug(slug):
        raise UnknownTenant(slug)
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT id FROM tenants WHERE slug = :s AND status = 'active'"), {"s": slug}
        ).scalar_one_or_none()
    if not isinstance(found, uuid.UUID):
        raise UnknownTenant(slug)
    return found


def active_tenants(settings: IngestSettings | None = None) -> list[str]:
    """Slugs of the active tenants (spec 017: the worker syncs each one's uploads)."""
    settings = settings or IngestSettings()  # type: ignore[call-arg]
    engine = create_engine(settings.database_url(), poolclass=NullPool)
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT slug FROM tenants WHERE status = 'active' ORDER BY slug")
            ).scalars()
            return [str(r) for r in rows]
    finally:
        engine.dispose()


def tenant_slug(tenant_id: uuid.UUID, settings: IngestSettings | None = None) -> str | None:
    """Slug of an active tenant by id (spec 019: an upload job names its tenant by id)."""
    settings = settings or IngestSettings()  # type: ignore[call-arg]
    engine = create_engine(settings.database_url(), poolclass=NullPool)
    try:
        with engine.connect() as conn:
            found = conn.execute(
                text("SELECT slug FROM tenants WHERE id = :id AND status = 'active'"),
                {"id": tenant_id},
            ).scalar_one_or_none()
    finally:
        engine.dispose()
    return str(found) if found is not None else None


def _tenant_engine(
    settings: IngestSettings, directory: Any, tenant_id: uuid.UUID, slug: str
) -> Any:
    """The tenant's own database as `rag_ingest_<slug>` (spec 020), else the directory itself."""
    with directory.connect() as conn:
        database = conn.execute(
            text("SELECT database_name FROM tenants WHERE id = :id"), {"id": tenant_id}
        ).scalar_one_or_none()
    if database is None:
        return directory
    password = load_passwords(settings.tenant_ingest_passwords_file).get(slug)
    if not password:
        raise TenantDatabaseUnavailable(slug)
    url = make_url(settings.database_url()).set(
        username=login_name("rag_ingest", slug), password=password, database=str(database)
    )
    return create_engine(url, hide_parameters=True, echo=False, poolclass=NullPool)


def run_sync(
    settings: IngestSettings | None = None, only: str | None = None, tenant: str | None = None
) -> dict[str, SyncReport]:
    """Production wiring: one sync per enabled source, in `sources.yaml` order.

    Each source gets its own store (`rag_ingest` connection, scoped to that source and to one
    tenant) and its own lock. Reads only `IngestSettings`, `SourceCredentials` and the
    non-secret YAML configs; the shared `Settings` (and with it `JWT_SECRET`) is never loaded in
    the sync process. `only` syncs one named source.

    `tenant` (spec 015 FR-011): None or `cubegle` syncs Cubegle's sources exactly as before;
    any other slug syncs that tenant's folder `data/tenants/<slug>/raw` with the local
    connector only. An unknown slug raises `UnknownTenant` before anything is written.
    """
    settings = settings or IngestSettings()  # type: ignore[call-arg]
    configure_logging()
    sources = SourcesConfig.model_validate(_yaml(SOURCES_CONFIG))
    creds = SourceCredentials()
    chunking = _yaml(RAG_CONFIG)["chunking"]
    engine = create_engine(
        settings.database_url(),
        hide_parameters=True,
        echo=False,
        poolclass=NullPool,
    )
    reports: dict[str, SyncReport] = {}
    data_engine = engine
    try:
        slug = tenant or CUBEGLE_SLUG
        tenant_id = _tenant_id(engine, slug)
        # Spec 020 FR-005: a tenant with its own database is written there, with its own login.
        data_engine = _tenant_engine(settings, engine, tenant_id, slug)
        # Spec 017: every tenant also has the admin-panel uploads as source `upload`.
        names = [*(sources.enabled() if slug == CUBEGLE_SLUG else ["local"]), UPLOAD_SOURCE]
        for name in names:
            if only is not None and name != only:
                continue
            with data_engine.connect() as conn:
                connector: Connector
                if name == UPLOAD_SOURCE:
                    connector = UploadConnector(conn, tenant_id)
                elif slug == CUBEGLE_SLUG:
                    connector = build(name, sources, creds)
                else:
                    root = TENANTS_ROOT / slug / "raw"
                    connector = LocalConnector(root, sources.connectors.local.manifest)
                report = sync(
                    connector,
                    SqlIngestionStore(conn, source=connector.source, tenant_id=tenant_id),
                    get_embedder(),
                    chunk_size=int(chunking["size"]),
                    overlap=int(chunking["overlap"]),
                    register_path=CANARY_REGISTER,
                )
                if isinstance(connector, UploadConnector) and report.aborted is None:
                    connector.mark_results(report)
                reports[name] = report
    finally:
        if data_engine is not engine:
            data_engine.dispose()
        engine.dispose()
    return reports
