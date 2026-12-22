"""Files an admin uploaded in the admin panel (spec 017 FR-007), as an ingestion source.

The rows live in `document_uploads`; this connector reads them for ONE tenant on the sync's own
`rag_ingest` connection (whose session tenant `SqlIngestionStore` has already set, so the row
policy shows only that tenant's uploads, and the query filters by tenant as well). Each upload
is the file `uploads/<filename>`; its readers are the emails and group names the API checked
and stored, resolved by the normal pipeline (unknown ones fail closed, like a manifest).

`load` marks the uploads still to ingest `processing` (spec 019); after the sync, `mark_results`
records per upload whether it was ingested or failed (with the skip reason code only, never text).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Connection, text

from rag.ingestion.base import SourceAcl, SourceFile, SyncReport
from rag.ingestion.connectors.local import kind_of

PREFIX = "uploads/"


@dataclass(frozen=True)
class _Row:
    filename: str
    emails: tuple[str, ...]
    groups: tuple[str, ...]


class UploadConnector:
    source = "upload"

    def __init__(self, conn: Connection, tenant_id: uuid.UUID) -> None:
        self._conn = conn
        self._tenant_id = tenant_id
        self._rows: dict[str, _Row] = {}
        self._todo: set[str] = set()

    def load(self) -> None:
        """Read this tenant's uploads; the ones still to ingest become `processing` (spec 019
        FR-004). Called inside the sync's lock, so no other sync is marking them. A `processing`
        row left by a sync that stopped part-way is taken again."""
        with self._conn.begin():
            rows = self._conn.execute(
                text(
                    "SELECT filename, allowed_emails, allowed_groups, status "
                    "FROM document_uploads WHERE tenant_id = :tid ORDER BY filename"
                ),
                {"tid": self._tenant_id},
            ).all()
            self._conn.execute(
                text(
                    "UPDATE document_uploads SET status = 'processing' WHERE tenant_id = :tid "
                    "AND status IN ('pending', 'processing')"
                ),
                {"tid": self._tenant_id},
            )
        self._rows = {
            PREFIX + r.filename: _Row(r.filename, tuple(r.allowed_emails), tuple(r.allowed_groups))
            for r in rows
        }
        self._todo = {PREFIX + r.filename for r in rows if r.status in ("pending", "processing")}

    def list_files(self) -> list[SourceFile]:
        return [SourceFile(path, kind_of(path), row.filename) for path, row in self._rows.items()]

    def read_acl(self, file: SourceFile) -> SourceAcl:
        row = self._rows[file.path]
        return SourceAcl(emails=row.emails, groups=row.groups)

    def read_bytes(self, file: SourceFile) -> bytes:
        row = self._rows[file.path]
        with self._conn.begin():
            data = self._conn.execute(
                text(
                    "SELECT content FROM document_uploads WHERE tenant_id = :tid AND filename = :f"
                ),
                {"tid": self._tenant_id, "f": row.filename},
            ).scalar_one()
        return bytes(data)

    def mark_results(self, report: SyncReport) -> None:
        """processing → failed (with the reason code) for files the sync reported, else
        ingested. Only the uploads this sync took; a newer one stays for its own job."""
        failed = {issue.path: issue.reason.value for issue in report.issues}
        with self._conn.begin():
            for path in sorted(self._todo):
                reason = failed.get(path)
                self._conn.execute(
                    text(
                        "UPDATE document_uploads SET status = :s, reason = :r, processed_at = now() "
                        "WHERE tenant_id = :tid AND filename = :f AND status = 'processing'"
                    ),
                    {
                        "tid": self._tenant_id,
                        "f": self._rows[path].filename,
                        "s": "failed" if reason else "ingested",
                        "r": reason,
                    },
                )
