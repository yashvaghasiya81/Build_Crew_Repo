"""`AdminStore` on Postgres as `rag_admin` (spec 017 FR-003).

Every method is one transaction that sets `app.user_id` to the acting admin (as rag_app, which
may call set_config) and then `SET LOCAL ROLE rag_admin`. From there the row policies of
migration 0011 only let it see and change rows of that admin's tenant, and every query below
ALSO filters by `tenant_id = :tid` (both layers, as for chunks). An id of another tenant
therefore finds nothing and becomes the same `NotFound` as an unknown id.

Access changes bump `acl_version` of every affected user in the same transaction (FR-005), so
cached answers and access refresh on their next request (invariant 2).

Spec 020: everything runs on the admin's tenant database (`TenantDatabases`), except the widget
settings, which live in the directory database: there `rag_app` reads and updates only the
admin's own tenant row (`WHERE id` AND the restrictive policy of migration 0013 on
`app.tenant_id`). A new user is also recorded in the directory, so their requests find it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from decimal import Decimal

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from rag.admin.base import (
    Actor,
    AdminDocument,
    AdminGroup,
    AdminUser,
    Conflict,
    Dashboard,
    DashboardDay,
    NotFound,
    Role,
    Upload,
    UsageDay,
    WidgetSettings,
)
from rag.shared import TenantDatabases, as_databases

UPLOAD_SOURCE = "upload"
UPLOAD_PREFIX = "uploads/"

_BUMP = text(
    "UPDATE users SET acl_version = acl_version + 1 WHERE tenant_id = :tid AND ("
    "id = ANY(CAST(:users AS uuid[])) OR id IN (SELECT user_id FROM user_groups "
    "WHERE tenant_id = :tid AND group_id = ANY(CAST(:groups AS uuid[]))))"
)


def _ids(values: Sequence[uuid.UUID] | None) -> list[str]:
    return [str(v) for v in values or ()]


class SqlAdminStore:
    def __init__(self, engine: Engine | TenantDatabases) -> None:
        self._db = as_databases(engine)

    @contextmanager
    def _tx(self, actor: Actor) -> Iterator[Connection]:
        with self._db.for_tenant(actor.tenant_id).begin() as conn:
            conn.execute(
                text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(actor.id)}
            )
            conn.execute(text("SET LOCAL ROLE rag_admin"))
            yield conn

    @staticmethod
    def _bump(
        conn: Connection,
        actor: Actor,
        users: Sequence[uuid.UUID] = (),
        groups: Sequence[uuid.UUID] = (),
    ) -> None:
        conn.execute(_BUMP, {"tid": actor.tenant_id, "users": _ids(users), "groups": _ids(groups)})

    # -- users ---------------------------------------------------------------------------

    def _users(self, conn: Connection, actor: Actor, user_id: uuid.UUID | None) -> list[AdminUser]:
        where = " AND u.id = :uid" if user_id else ""
        rows = conn.execute(
            text(
                "SELECT u.id, u.email, u.role, u.disabled, "
                "coalesce(array_agg(ug.group_id) FILTER (WHERE ug.group_id IS NOT NULL), '{}') "
                "AS groups FROM users u LEFT JOIN user_groups ug "
                "ON ug.user_id = u.id AND ug.tenant_id = u.tenant_id "
                f"WHERE u.tenant_id = :tid{where} GROUP BY u.id ORDER BY u.email"
            ),
            {"tid": actor.tenant_id, "uid": user_id},
        ).all()
        return [AdminUser(r.id, r.email, r.role, r.disabled, tuple(r.groups)) for r in rows]

    def list_users(self, actor: Actor) -> list[AdminUser]:
        with self._tx(actor) as conn:
            return self._users(conn, actor, None)

    def add_user(self, actor: Actor, email: str, role: Role) -> AdminUser:
        try:
            with self._tx(actor) as conn:
                new_id = conn.execute(
                    text(
                        "INSERT INTO users (tenant_id, email, role) VALUES (:tid, :email, :role) "
                        "RETURNING id"
                    ),
                    {"tid": actor.tenant_id, "email": email, "role": role},
                ).scalar_one()
                added = self._users(conn, actor, new_id)[0]
        except IntegrityError:
            raise Conflict("A user with this email already exists.") from None
        self._db.register_user(actor.tenant_id, new_id)  # spec 020: the directory row
        return added

    def update_user(
        self, actor: Actor, user_id: uuid.UUID, role: Role | None, disabled: bool | None
    ) -> AdminUser:
        with self._tx(actor) as conn:
            # Lock the tenant's admins so two admins can't demote each other at once.
            admins = {
                r.id
                for r in conn.execute(
                    text(
                        "SELECT id FROM users WHERE tenant_id = :tid AND role = 'admin' "
                        "AND NOT disabled FOR UPDATE"
                    ),
                    {"tid": actor.tenant_id},
                )
            }
            found = self._users(conn, actor, user_id)
            if not found:
                raise NotFound("Not found.")
            if user_id == actor.id and (disabled or role == "member"):
                raise Conflict("You can't disable yourself or remove your own admin role.")
            loses_admin = user_id in admins and (disabled or role == "member")
            if loses_admin and len(admins) <= 1:
                raise Conflict("The company needs at least one active admin.")
            conn.execute(
                text(
                    "UPDATE users SET role = coalesce(:role, role), "
                    "disabled = coalesce(:disabled, disabled) WHERE tenant_id = :tid AND id = :uid"
                ),
                {"tid": actor.tenant_id, "uid": user_id, "role": role, "disabled": disabled},
            )
            return self._users(conn, actor, user_id)[0]

    # -- groups --------------------------------------------------------------------------

    def _groups(
        self, conn: Connection, actor: Actor, group_id: uuid.UUID | None
    ) -> list[AdminGroup]:
        where = " AND g.id = :gid" if group_id else ""
        rows = conn.execute(
            text(
                "SELECT g.id, g.name, "
                "coalesce(array_agg(ug.user_id) FILTER (WHERE ug.user_id IS NOT NULL), '{}') "
                "AS members FROM groups g LEFT JOIN user_groups ug "
                "ON ug.group_id = g.id AND ug.tenant_id = g.tenant_id "
                f"WHERE g.tenant_id = :tid{where} GROUP BY g.id ORDER BY g.name"
            ),
            {"tid": actor.tenant_id, "gid": group_id},
        ).all()
        return [AdminGroup(r.id, r.name, tuple(r.members)) for r in rows]

    def list_groups(self, actor: Actor) -> list[AdminGroup]:
        with self._tx(actor) as conn:
            return self._groups(conn, actor, None)

    def create_group(self, actor: Actor, name: str) -> AdminGroup:
        try:
            with self._tx(actor) as conn:
                gid = conn.execute(
                    text("INSERT INTO groups (tenant_id, name) VALUES (:tid, :name) RETURNING id"),
                    {"tid": actor.tenant_id, "name": name},
                ).scalar_one()
                return self._groups(conn, actor, gid)[0]
        except IntegrityError:
            raise Conflict("A group with this name already exists.") from None

    def delete_group(self, actor: Actor, group_id: uuid.UUID) -> None:
        with self._tx(actor) as conn:
            if not self._groups(conn, actor, group_id):
                raise NotFound("Not found.")
            self._bump(conn, actor, groups=[group_id])  # before the memberships go
            conn.execute(
                text("DELETE FROM groups WHERE tenant_id = :tid AND id = :gid"),
                {"tid": actor.tenant_id, "gid": group_id},
            )

    def set_member(
        self, actor: Actor, group_id: uuid.UUID, user_id: uuid.UUID, member: bool
    ) -> None:
        with self._tx(actor) as conn:
            if not self._groups(conn, actor, group_id) or not self._users(conn, actor, user_id):
                raise NotFound("Not found.")
            params = {"tid": actor.tenant_id, "gid": group_id, "uid": user_id}
            if member:
                changed = conn.execute(
                    text(
                        "INSERT INTO user_groups (tenant_id, user_id, group_id) "
                        "VALUES (:tid, :uid, :gid) ON CONFLICT DO NOTHING RETURNING user_id"
                    ),
                    params,
                ).first()
            else:
                changed = conn.execute(
                    text(
                        "DELETE FROM user_groups WHERE tenant_id = :tid AND user_id = :uid "
                        "AND group_id = :gid RETURNING user_id"
                    ),
                    params,
                ).first()
            if changed is not None:
                self._bump(conn, actor, users=[user_id])

    # -- documents -----------------------------------------------------------------------

    def list_documents(self, actor: Actor) -> list[AdminDocument]:
        with self._tx(actor) as conn:
            docs = conn.execute(
                text(
                    "SELECT id, title, source, allowed_users, allowed_groups, updated_at "
                    "FROM documents WHERE tenant_id = :tid ORDER BY title"
                ),
                {"tid": actor.tenant_id},
            ).all()
            waiting = conn.execute(
                text(
                    "SELECT id, filename, status, reason, created_at FROM document_uploads "
                    "WHERE tenant_id = :tid AND status <> 'ingested' ORDER BY created_at"
                ),
                {"tid": actor.tenant_id},
            ).all()
        items = [
            AdminDocument(
                d.id,
                "document",
                d.title,
                d.source,
                "ingested",
                tuple(d.allowed_users),
                tuple(d.allowed_groups),
                None,
                d.updated_at,
            )
            for d in docs
        ]
        items += [
            AdminDocument(
                u.id, "upload", u.filename, UPLOAD_SOURCE, u.status, (), (), u.reason, u.created_at
            )
            for u in waiting
        ]
        return items

    def upload(self, actor: Actor, upload: Upload) -> uuid.UUID:
        try:
            with self._tx(actor) as conn:
                emails = conn.execute(
                    text(
                        "SELECT id, email FROM users WHERE tenant_id = :tid "
                        "AND id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"tid": actor.tenant_id, "ids": _ids(upload.user_ids)},
                ).all()
                names = conn.execute(
                    text(
                        "SELECT id, name FROM groups WHERE tenant_id = :tid "
                        "AND id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"tid": actor.tenant_id, "ids": _ids(upload.group_ids)},
                ).all()
                # Every chosen reader must be in this tenant (FR-007): fail closed.
                if len(emails) != len(set(upload.user_ids)) or len(names) != len(
                    set(upload.group_ids)
                ):
                    raise NotFound("Not found.")
                return uuid.UUID(
                    str(
                        conn.execute(
                            text(
                                "INSERT INTO document_uploads (tenant_id, filename, content, "
                                "allowed_emails, allowed_groups, uploaded_by) VALUES (:tid, "
                                ":name, :content, :emails, :groups, :by) RETURNING id"
                            ),
                            {
                                "tid": actor.tenant_id,
                                "name": upload.filename,
                                "content": upload.content,
                                "emails": sorted(r.email for r in emails),
                                "groups": sorted(r.name for r in names),
                                "by": actor.id,
                            },
                        ).scalar_one()
                    )
                )
        except IntegrityError:
            raise Conflict("A file with this name exists. Delete it first.") from None

    def delete_document(self, actor: Actor, item_id: uuid.UUID) -> None:
        params = {"tid": actor.tenant_id, "id": item_id}
        with self._tx(actor) as conn:
            doc = conn.execute(
                text(
                    "SELECT id, source, source_id, allowed_users, allowed_groups FROM documents "
                    "WHERE tenant_id = :tid AND id = :id"
                ),
                params,
            ).one_or_none()
            if doc is not None:
                if doc.source != UPLOAD_SOURCE:
                    raise Conflict("This document comes from a synced source; remove it there.")
                self._bump(conn, actor, doc.allowed_users, doc.allowed_groups)
                conn.execute(
                    text("DELETE FROM documents WHERE tenant_id = :tid AND id = :id"), params
                )
                conn.execute(
                    text("DELETE FROM document_uploads WHERE tenant_id = :tid AND filename = :f"),
                    {"tid": actor.tenant_id, "f": doc.source_id.removeprefix(UPLOAD_PREFIX)},
                )
                return
            gone = conn.execute(
                text(
                    "DELETE FROM document_uploads WHERE tenant_id = :tid AND id = :id "
                    "RETURNING filename"
                ),
                params,
            ).first()
            if gone is None:
                raise NotFound("Not found.")
            stale = conn.execute(
                text(
                    "SELECT id, allowed_users, allowed_groups FROM documents WHERE tenant_id = :tid "
                    "AND source = :src AND source_id = :sid"
                ),
                {
                    "tid": actor.tenant_id,
                    "src": UPLOAD_SOURCE,
                    "sid": UPLOAD_PREFIX + gone.filename,
                },
            ).one_or_none()
            if stale is not None:
                self._bump(conn, actor, stale.allowed_users, stale.allowed_groups)
                conn.execute(
                    text("DELETE FROM documents WHERE tenant_id = :tid AND id = :id"),
                    {"tid": actor.tenant_id, "id": stale.id},
                )

    # -- widget and usage ----------------------------------------------------------------

    @staticmethod
    def _widget(conn: Connection, actor: Actor) -> WidgetSettings:
        row = conn.execute(
            text(
                "SELECT slug, widget_key, allowed_origins, widget_title, widget_color "
                "FROM tenants WHERE id = :tid"
            ),
            {"tid": actor.tenant_id},
        ).one()
        return WidgetSettings(
            row.slug, row.widget_key, tuple(row.allowed_origins), row.widget_title, row.widget_color
        )

    @contextmanager
    def _directory_tx(self, actor: Actor) -> Iterator[Connection]:
        """The admin's own tenant row in the directory database (spec 020 FR-004)."""
        with self._db.control.begin() as conn:
            conn.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(actor.tenant_id)},
            )
            yield conn

    def get_widget(self, actor: Actor) -> WidgetSettings:
        with self._directory_tx(actor) as conn:
            return self._widget(conn, actor)

    def update_widget(
        self, actor: Actor, origins: tuple[str, ...], title: str, color: str
    ) -> WidgetSettings:
        with self._directory_tx(actor) as conn:
            conn.execute(
                text(
                    "UPDATE tenants SET allowed_origins = :o, widget_title = :t, "
                    "widget_color = :c WHERE id = :tid"
                ),
                {"tid": actor.tenant_id, "o": list(origins), "t": title, "c": color},
            )
            return self._widget(conn, actor)

    def usage(self, actor: Actor, days: int) -> list[UsageDay]:
        with self._tx(actor) as conn:
            rows = conn.execute(
                text(
                    "SELECT (created_at AT TIME ZONE 'UTC')::date AS day, count(*) AS questions, "
                    "count(*) FILTER (WHERE outcome IN ('answer', 'follow_up')) AS answered, "
                    "count(*) FILTER (WHERE outcome = 'no_answer') AS no_answer, "
                    "count(*) FILTER (WHERE outcome IN ('refused', 'withheld')) AS refused "
                    "FROM audit_log WHERE tenant_id = :tid "
                    "AND created_at >= now() - make_interval(days => :days) "
                    "GROUP BY 1 ORDER BY 1"
                ),
                {"tid": actor.tenant_id, "days": days},
            ).all()
        return [UsageDay(r.day, r.questions, r.answered, r.no_answer, r.refused) for r in rows]

    def dashboard(self, actor: Actor, days: int) -> Dashboard:
        # GROUPING SETS: one read gives the days and the total (day NULL). People are counted,
        # never listed. Times leave out failed requests and refusals, which do no real work.
        with self._tx(actor) as conn:
            rows = conn.execute(
                text(
                    "SELECT day, count(*) AS questions, count(DISTINCT user_id) AS people, "
                    "count(*) FILTER (WHERE outcome IN ('answer', 'follow_up')) AS answered, "
                    "count(*) FILTER (WHERE outcome IN ('no_answer', 'not_available')) "
                    "AS no_answer, "
                    "count(*) FILTER (WHERE outcome IN ('refused', 'withheld')) AS refused, "
                    "count(*) FILTER (WHERE outcome = 'error') AS failed, "
                    "count(*) FILTER (WHERE cache_hit) AS cached, "
                    "count(*) FILTER (WHERE outcome = 'answer' "
                    "AND route IN ('vector', 'overview', 'catalog')) AS documents, "
                    "count(*) FILTER (WHERE outcome = 'answer' AND route = 'sql') AS records, "
                    "count(*) FILTER (WHERE outcome = 'answer' AND route = 'both') AS both_, "
                    "avg(ms) AS average_ms, "
                    "percentile_cont(0.5) WITHIN GROUP (ORDER BY ms) AS typical_ms, "
                    "percentile_cont(0.95) WITHIN GROUP (ORDER BY ms) AS slow_ms "
                    "FROM (SELECT user_id, outcome, route, cache_hit, (created_at AT TIME ZONE 'UTC')::date AS day, "
                    "CASE WHEN outcome IN ('answer', 'follow_up', 'no_answer') "
                    "THEN latency_ms END AS ms FROM audit_log WHERE tenant_id = :tid "
                    "AND created_at >= now() - make_interval(days => :days)) q "
                    "GROUP BY GROUPING SETS ((day), ()) ORDER BY day NULLS LAST"
                ),
                {"tid": actor.tenant_id, "days": days},
            ).all()
        total = rows[-1]  # the empty grouping set always gives one row, last
        return Dashboard(
            questions=total.questions,
            people=total.people,
            answered=total.answered,
            no_answer=total.no_answer,
            refused=total.refused,
            failed=total.failed,
            cached=total.cached,
            documents=total.documents,
            records=total.records,
            both=total.both_,
            average_ms=_whole(total.average_ms),
            typical_ms=_whole(total.typical_ms),
            slow_ms=_whole(total.slow_ms),
            days=tuple(
                DashboardDay(
                    r.day,
                    r.questions,
                    r.people,
                    r.answered,
                    r.no_answer,
                    r.refused,
                    r.failed,
                    _whole(r.typical_ms),
                )
                for r in rows[:-1]
            ),
        )


def _whole(value: float | Decimal | None) -> int | None:
    return None if value is None else round(value)
