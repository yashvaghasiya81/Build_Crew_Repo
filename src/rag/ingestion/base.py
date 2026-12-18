"""Interfaces (Protocols) and value types for ingestion (spec 002).

Nothing here touches the database or the file system; `local_connector.py` and
`sql_store.py` implement these Protocols, and `service.py` drives them.
"""

import enum
import uuid
from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

# One advisory-lock key for everything that must not run during a sync: sync itself
# (pg_try_advisory_lock) and every group-membership writer (pg_advisory_xact_lock).
# Always use this single-bigint form; the (int, int) form is a separate keyspace.
SYNC_LOCK_KEY: int = 0x0002_1A6E_57  # "002 ingest"


class SkipReason(enum.StrEnum):
    """Why a file or entry was skipped or rejected, or why a sync aborted.

    These codes are the only "reason" text that ever reaches logs or the sync report,
    so no document text, note or canary can leak through an error message (FR-041).
    """

    UNSUPPORTED_TYPE = "unsupported_type"
    UNPARSEABLE = "unparseable"
    NO_TEXT = "no_text"
    NO_MANIFEST_ENTRY = "no_manifest_entry"
    UNREADABLE_ENTRY = "unreadable_entry"
    UNKNOWN_USER = "unknown_user"
    UNKNOWN_GROUP = "unknown_group"
    ENTRY_WITHOUT_FILE = "entry_without_file"
    BAD_TABLE = "bad_table"
    UNKNOWN_OWNER = "unknown_owner"
    CHANGE_FAILED = "change_failed"
    SOURCE_MISSING = "source_missing"
    MANIFEST_UNUSABLE = "manifest_unusable"
    REGISTER_IN_SOURCE = "register_in_source"


class FileKind(enum.StrEnum):
    DOCUMENT = "document"
    TABLE = "table"
    UNSUPPORTED = "unsupported"


class SyncRefused(Exception):
    """Another sync (or a membership writer) holds the sync lock; nothing was changed."""


class ManifestUnusable(Exception):
    """The access manifest is unparseable as a whole (FR-054); the sync must abort."""


class SourceMissing(Exception):
    """The configured source folder does not exist (FR-024); the sync must abort."""


@dataclass(frozen=True)
class SourceFile:
    """A file under the source root. `path` is POSIX, relative to the root."""

    path: str
    kind: FileKind


@dataclass(frozen=True)
class DocumentEntry:
    """A valid manifest entry for a document: principals by email and group name."""

    path: str
    users: tuple[str, ...]
    groups: tuple[str, ...]


@dataclass(frozen=True)
class TableEntry:
    """A valid manifest entry for a table source file and its target table."""

    path: str
    table: str


@dataclass(frozen=True)
class Manifest:
    """The parsed access manifest.

    `documents` and `tables` hold only valid entries, keyed by path. `unreadable`
    holds paths whose entry was malformed or duplicated (FR-028); a path appears in
    exactly one of the three.
    """

    documents: dict[str, DocumentEntry]
    tables: dict[str, TableEntry]
    unreadable: frozenset[str]


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    text: str
    embedding: Sequence[float]


@dataclass(frozen=True)
class StoredDocument:
    """What the database currently holds for one document."""

    id: uuid.UUID
    source_id: str
    content_hash: str | None
    allowed_users: tuple[uuid.UUID, ...]
    allowed_groups: tuple[uuid.UUID, ...]


@dataclass(frozen=True)
class DocumentChange:
    """A full write of one document: its row, its chunks (replaced) and its ACL."""

    source_id: str
    title: str
    content_hash: str
    allowed_users: tuple[uuid.UUID, ...]
    allowed_groups: tuple[uuid.UUID, ...]
    chunks: tuple[Chunk, ...]


@dataclass(frozen=True)
class TableRow:
    owner: uuid.UUID
    values: dict[str, object]


@dataclass(frozen=True)
class TableLoad:
    """Every row of one table source file, already validated and owner-resolved."""

    source_id: str
    table: str
    content_hash: str
    rows: tuple[TableRow, ...]


@dataclass(frozen=True)
class Issue:
    """One skipped or rejected file or entry. `principal` is set only for unknown
    users or groups (the email or group name the manifest named)."""

    path: str
    reason: SkipReason
    principal: str | None = None


@dataclass
class SyncReport:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    skipped: int = 0
    issues: list[Issue] = field(default_factory=list)
    aborted: SkipReason | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "added": self.added,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "deleted": self.deleted,
            "skipped": self.skipped,
            "issues": [
                {"path": i.path, "reason": i.reason.value, "principal": i.principal}
                for i in self.issues
            ],
            "aborted": self.aborted.value if self.aborted else None,
        }


class Connector(Protocol):
    """A source of files plus their access manifest. `LocalConnector` today."""

    root: Path

    def list_files(self) -> list[SourceFile]:
        """Every file under the root except the manifest; raises `SourceMissing`."""
        ...

    def read_manifest(self) -> Manifest:
        """Parse the manifest; raises `ManifestUnusable` if unparseable as a whole."""
        ...

    def read_bytes(self, file: SourceFile) -> bytes: ...


class IngestionStore(Protocol):
    """Database side of a sync. Every mutating method is one transaction that also
    bumps `acl_version` for every affected user (FR-060, FR-061)."""

    def lock(self) -> AbstractContextManager[bool]:
        """Hold the sync lock for the whole sync; yields False if it is taken."""
        ...

    def current_documents(self) -> dict[str, StoredDocument]: ...

    def resolve_users(self, emails: Sequence[str]) -> dict[str, uuid.UUID]: ...

    def resolve_groups(self, names: Sequence[str]) -> dict[str, uuid.UUID]: ...

    def write_document(self, change: DocumentChange) -> None: ...

    def update_acl(
        self,
        source_id: str,
        allowed_users: tuple[uuid.UUID, ...],
        allowed_groups: tuple[uuid.UUID, ...],
    ) -> None: ...

    def delete_document(self, source_id: str) -> None: ...

    def table_sources(self) -> dict[str, str]:
        """Loaded table source files: source_id -> content hash."""
        ...

    def load_table(self, load: TableLoad) -> None: ...

    def remove_table_source(self, source_id: str) -> None: ...
