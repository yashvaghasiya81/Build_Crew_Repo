"""`IngestionStore` on Postgres, as the `rag_ingest` role (spec 002).

One connection carries the sync's session-level advisory lock and every per-document
transaction, so if the connection drops the sync fails instead of carrying on unlocked.

Each mutating method is one transaction that:
- locks the document row and reads its *current* ACL (not a start-of-sync snapshot),
- applies the change; chunk ACLs are always copied in SQL from the `documents` row, so
  the two can never drift (FR-026),
- bumps `acl_version` by exactly 1 for every user who could see the document before or
  can see it after, members of its groups included (FR-031, FR-033, FR-060, FR-061).

Spec 015: a store belongs to ONE tenant. It sets the session setting `app.tenant_id` on its
connection, which the `*_ingest_tenant` RLS policies require on every row `rag_ingest` reads or
writes, and every query here also filters by that tenant (both layers). New rows get the tenant
from the column default (`app_row_tenant()`).

Statements are parameterised; the engine is created with `hide_parameters=True` by
`service.run_sync`, so a database error never carries chunk text into a message.
"""

import json
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Connection, text

from rag.ingestion.base import (
    SYNC_LOCK_KEY,
    DocumentChange,
    SkipReason,
    StoredDocument,
    TableLoad,
)
from rag.ingestion.tables import PREDEFINED_TABLES, TableRejected, TableSpec
from rag.shared.tenancy import CUBEGLE_TENANT_ID

_OLD_ACL = text(
    "SELECT id, allowed_users, allowed_groups FROM documents "
    "WHERE tenant_id = :tid AND source = :source AND source_id = :sid FOR UPDATE"
)

_BUMP = text(
    "UPDATE users SET acl_version = acl_version + 1 "
    "WHERE id = ANY(CAST(:users AS uuid[])) "
    "OR id IN (SELECT user_id FROM user_groups WHERE group_id = ANY(CAST(:groups AS uuid[])))"
)

_INSERT_CHUNK = text(
    "INSERT INTO chunks (document_id, ordinal, text, embedding, allowed_users, allowed_groups) "
    "SELECT d.id, :ordinal, :text, CAST(:embedding AS vector), d.allowed_users, d.allowed_groups "
    "FROM documents d WHERE d.id = :doc"
)

_COPY_ACL_TO_CHUNKS = text(
    "UPDATE chunks c SET allowed_users = d.allowed_users, allowed_groups = d.allowed_groups "
    "FROM documents d WHERE d.id = c.document_id AND d.id = :doc"
)


def _vector(values: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


class SqlIngestionStore:
    """Store for one source: every read, write and delete is scoped to `source` (spec 008, FR-013)."""

    def __init__(
        self, conn: Connection, source: str = "local", tenant_id: uuid.UUID = CUBEGLE_TENANT_ID
    ) -> None:
        self._conn = conn
        self.source = source
        self.tenant_id = tenant_id
        # Session-level: it holds for every transaction of this connection. A plain SET, as
        # rag_ingest may not call set_config (migration 0004); the value is a uuid.UUID
        # rendered by Python, never text from a source file.
        tid = str(uuid.UUID(str(tenant_id)))
        with conn.begin():
            conn.execute(text(f"SET app.tenant_id = '{tid}'"))

    # -- lock and reads --------------------------------------------------------------

    @contextmanager
    def lock(self) -> Iterator[bool]:
        with self._conn.begin():
            got = bool(
                self._conn.execute(
                    text("SELECT pg_try_advisory_lock(:k)"), {"k": SYNC_LOCK_KEY}
                ).scalar_one()
            )
        try:
            yield got
        finally:
            if got:
                if self._conn.in_transaction():
                    self._conn.rollback()
                with self._conn.begin():
                    self._conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": SYNC_LOCK_KEY})

    def current_documents(self) -> dict[str, StoredDocument]:
        with self._conn.begin():
            rows = self._conn.execute(
                text(
                    "SELECT id, source_id, content_hash, allowed_users, allowed_groups, title "
                    "FROM documents WHERE tenant_id = :tid AND source = :source"
                ),
                {"tid": self.tenant_id, "source": self.source},
            ).all()
        return {
            r.source_id: StoredDocument(
                id=r.id,
                source_id=r.source_id,
                content_hash=r.content_hash,
                allowed_users=tuple(r.allowed_users),
                allowed_groups=tuple(r.allowed_groups),
                title=r.title,
            )
            for r in rows
        }

    def resolve_users(self, emails: Sequence[str]) -> dict[str, uuid.UUID]:
        """Keys are lower-cased emails: matching ignores case (spec 008, FR-008). An email
        that matches more than one user is left out, so the file fails closed."""
        if not emails:
            return {}
        wanted = sorted({e.lower() for e in emails})
        with self._conn.begin():
            rows = self._conn.execute(
                text(
                    "SELECT lower(email) AS email, id FROM users "
                    "WHERE tenant_id = :tid AND lower(email) = ANY(:emails)"
                ),
                {"tid": self.tenant_id, "emails": wanted},
            ).all()
        found: dict[str, list[uuid.UUID]] = {}
        for r in rows:
            found.setdefault(r.email, []).append(r.id)
        return {email: ids[0] for email, ids in found.items() if len(ids) == 1}

    def resolve_groups(self, names: Sequence[str]) -> dict[str, uuid.UUID]:
        """Keys are group names exactly as the source gives them: group names are not
        case-folded, so `HR` and `hr` stay two different groups (spec 002)."""
        if not names:
            return {}
        wanted = sorted(set(names))
        with self._conn.begin():
            rows = self._conn.execute(
                text("SELECT name, id FROM groups WHERE tenant_id = :tid AND name = ANY(:names)"),
                {"tid": self.tenant_id, "names": wanted},
            ).all()
        return {r.name: r.id for r in rows}

    # -- document changes (one transaction each) -------------------------------------

    def _old(self, source_id: str) -> Any:
        return self._conn.execute(
            _OLD_ACL, {"tid": self.tenant_id, "source": self.source, "sid": source_id}
        ).one_or_none()

    def _bump(self, users: set[uuid.UUID], groups: set[uuid.UUID]) -> None:
        if users or groups:
            self._conn.execute(_BUMP, {"users": list(users), "groups": list(groups)})

    def write_document(self, change: DocumentChange) -> None:
        users, groups = list(change.allowed_users), list(change.allowed_groups)
        with self._conn.begin():
            old = self._old(change.source_id)
            if old is None:
                doc_id = self._conn.execute(
                    text(
                        "INSERT INTO documents (source, source_id, title, content_hash, "
                        "allowed_users, allowed_groups) VALUES (:source, :sid, :title, :hash, "
                        "CAST(:users AS uuid[]), CAST(:groups AS uuid[])) RETURNING id"
                    ),
                    {
                        "source": self.source,
                        "sid": change.source_id,
                        "title": change.title,
                        "hash": change.content_hash,
                        "users": users,
                        "groups": groups,
                    },
                ).scalar_one()
                old_users: set[uuid.UUID] = set()
                old_groups: set[uuid.UUID] = set()
            else:
                doc_id = old.id
                old_users, old_groups = set(old.allowed_users), set(old.allowed_groups)
                self._conn.execute(
                    text(
                        "UPDATE documents SET title = :title, content_hash = :hash, "
                        "allowed_users = CAST(:users AS uuid[]), "
                        "allowed_groups = CAST(:groups AS uuid[]), updated_at = now() "
                        "WHERE id = :doc"
                    ),
                    {
                        "title": change.title,
                        "hash": change.content_hash,
                        "users": users,
                        "groups": groups,
                        "doc": doc_id,
                    },
                )
                self._conn.execute(
                    text("DELETE FROM chunks WHERE document_id = :doc"), {"doc": doc_id}
                )
            if change.chunks:
                self._conn.execute(
                    _INSERT_CHUNK,
                    [
                        {
                            "doc": doc_id,
                            "ordinal": c.ordinal,
                            "text": c.text,
                            "embedding": _vector(c.embedding),
                        }
                        for c in change.chunks
                    ],
                )
            self._bump(old_users | set(users), old_groups | set(groups))

    def update_acl(
        self,
        source_id: str,
        allowed_users: tuple[uuid.UUID, ...],
        allowed_groups: tuple[uuid.UUID, ...],
    ) -> None:
        with self._conn.begin():
            old = self._old(source_id)
            if old is None:
                return
            self._conn.execute(
                text(
                    "UPDATE documents SET allowed_users = CAST(:users AS uuid[]), "
                    "allowed_groups = CAST(:groups AS uuid[]), updated_at = now() "
                    "WHERE id = :doc"
                ),
                {"users": list(allowed_users), "groups": list(allowed_groups), "doc": old.id},
            )
            self._conn.execute(_COPY_ACL_TO_CHUNKS, {"doc": old.id})
            self._bump(
                set(old.allowed_users) | set(allowed_users),
                set(old.allowed_groups) | set(allowed_groups),
            )

    def update_title(self, source_id: str, title: str) -> None:
        """Rename only: the document keeps its chunks and access; no `acl_version` bump."""
        with self._conn.begin():
            old = self._old(source_id)
            if old is None:
                return
            self._conn.execute(
                text("UPDATE documents SET title = :title, updated_at = now() WHERE id = :doc"),
                {"title": title, "doc": old.id},
            )

    def delete_document(self, source_id: str) -> None:
        with self._conn.begin():
            old = self._old(source_id)
            if old is None:
                return
            self._conn.execute(text("DELETE FROM documents WHERE id = :doc"), {"doc": old.id})
            self._bump(set(old.allowed_users), set(old.allowed_groups))

    # -- tables (US5) -----------------------------------------------------------------

    def table_sources(self) -> dict[str, str]:
        with self._conn.begin():
            rows = self._conn.execute(
                text("SELECT source_id, content_hash FROM table_sources WHERE tenant_id = :tid"),
                {"tid": self.tenant_id},
            ).all()
        return {r.source_id: r.content_hash for r in rows}

    def _check_owner_scoped(self, spec: TableSpec) -> None:
        """Refuse to register a table `rag_reader` could read beyond its own rows: RLS must
        be enabled and forced, the owner column must exist, and every permissive SELECT/ALL
        policy reaching `rag_reader` (PUBLIC or a role it belongs to) must be the owner
        check (FR-046). Policies for other roles (e.g. `rag_ingest`) don't reach it."""
        flags = self._conn.execute(
            text(
                "SELECT c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                "WHERE c.oid = to_regclass(:t)"
            ),
            {"t": f"rag.{spec.name}"},
        ).one_or_none()
        if flags is None or not (flags.relrowsecurity and flags.relforcerowsecurity):
            raise TableRejected(SkipReason.BAD_TABLE)
        has_owner = self._conn.execute(
            text(
                "SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass(:t) "
                "AND attname = :col AND NOT attisdropped"
            ),
            {"t": f"rag.{spec.name}", "col": spec.owner_column},
        ).first()
        quals = (
            self._conn.execute(
                text(
                    "SELECT p.qual FROM pg_policies p "
                    "WHERE p.schemaname = 'rag' AND p.tablename = :name "
                    "AND p.permissive = 'PERMISSIVE' AND p.cmd IN ('SELECT', 'ALL') "
                    "AND EXISTS (SELECT 1 FROM unnest(p.roles) r WHERE r = 'public' "
                    "OR (r <> 'public' AND pg_has_role('rag_reader', r, 'MEMBER')))"
                ),
                {"name": spec.name},
            )
            .scalars()
            .all()
        )
        expected = f"({spec.owner_column} = app_current_user())"
        if has_owner is None or not quals or any(q != expected for q in quals):
            raise TableRejected(SkipReason.BAD_TABLE)

    def load_table(self, load: TableLoad) -> None:
        """One transaction: replace this file's rows, record the source, register the table
        in the catalog. Any error rolls back and keeps the previous rows (FR-043, FR-064)."""
        spec = PREDEFINED_TABLES[load.table]
        # Table and column names come only from PREDEFINED_TABLES, never from a source file.
        cols = [spec.owner_column, *(c[0] for c in spec.columns), "source_id"]
        insert = text(
            f'INSERT INTO "{spec.name}" ({", ".join(cols)}) '
            f"VALUES ({', '.join(':' + c for c in cols)})"
        )
        with self._conn.begin():
            self._check_owner_scoped(spec)
            self._conn.execute(
                text(f'DELETE FROM "{spec.name}" WHERE tenant_id = :tid AND source_id = :sid'),
                {"tid": self.tenant_id, "sid": load.source_id},
            )
            for row in load.rows:
                self._conn.execute(
                    insert,
                    {spec.owner_column: row.owner, **row.values, "source_id": load.source_id},
                )
            self._conn.execute(
                text(
                    "INSERT INTO table_sources (source_id, table_name, content_hash) "
                    "VALUES (:sid, :t, :h) ON CONFLICT (tenant_id, source_id) DO UPDATE SET "
                    "table_name = EXCLUDED.table_name, content_hash = EXCLUDED.content_hash, "
                    "loaded_at = now()"
                ),
                {"sid": load.source_id, "t": spec.name, "h": load.content_hash},
            )
            self._conn.execute(
                text(
                    "INSERT INTO table_catalog (table_name, description, columns, owner_column) "
                    "VALUES (:t, :d, CAST(:c AS jsonb), :o) ON CONFLICT (tenant_id, table_name) DO UPDATE "
                    "SET description = EXCLUDED.description, columns = EXCLUDED.columns, "
                    "owner_column = EXCLUDED.owner_column"
                ),
                {
                    "t": spec.name,
                    "d": spec.description,
                    "c": json.dumps(spec.catalog_columns()),
                    "o": spec.owner_column,
                },
            )

    def remove_table_source(self, source_id: str) -> None:
        """The file is gone: delete its rows and its source record, and drop the catalog
        entry once the table has no rows left (FR-048)."""
        with self._conn.begin():
            table = self._conn.execute(
                text(
                    "SELECT table_name FROM table_sources WHERE tenant_id = :tid AND source_id = :sid"
                ),
                {"tid": self.tenant_id, "sid": source_id},
            ).scalar_one_or_none()
            if table is None or table not in PREDEFINED_TABLES:
                return
            self._conn.execute(
                text(f'DELETE FROM "{table}" WHERE tenant_id = :tid AND source_id = :sid'),
                {"tid": self.tenant_id, "sid": source_id},
            )
            self._conn.execute(
                text("DELETE FROM table_sources WHERE tenant_id = :tid AND source_id = :sid"),
                {"tid": self.tenant_id, "sid": source_id},
            )
            left = self._conn.execute(
                text(f'SELECT count(*) FROM "{table}" WHERE tenant_id = :tid'),
                {"tid": self.tenant_id},
            ).scalar_one()
            if left == 0:
                self._conn.execute(
                    text("DELETE FROM table_catalog WHERE tenant_id = :tid AND table_name = :t"),
                    {"tid": self.tenant_id, "t": table},
                )
