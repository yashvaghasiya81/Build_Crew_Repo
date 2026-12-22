"""UserGroupStore backed by the `users`, `groups`, `user_groups` and `tenants` tables.

Every call runs a fresh query, so a group change in the database is seen on the very next
request. `rag_app` has SELECT on these tables (migrations 0001, 0009); they have no RLS, so a
user can be found before anyone is signed in. The user's tenant and its status come from the
same row on every request (spec 015 FR-003, FR-004); an email is looked up within one tenant.

Spec 020: tenants (status, login and widget settings) are read from the directory database;
users and groups from the tenant's own database, found from the directory (`TenantDatabases`).
With a plain engine both are the same database.
"""

import uuid

from sqlalchemy import Engine, text

from rag.access.base import TenantInfo, UserRecord
from rag.access.memory_store import normalize_email
from rag.shared import CUBEGLE_TENANT_ID, TenantDatabases, as_databases

_USER_SELECT = (
    "SELECT u.id, u.email, u.password_hash, u.acl_version, u.tenant_id, u.role, u.disabled "
    "FROM users u"
)


class SqlUserGroupStore:
    def __init__(self, engine: Engine | TenantDatabases) -> None:
        self._db = as_databases(engine)
        self._engine = self._db.control  # tenants: the directory database

    def _tenant_active(self, tenant_id: uuid.UUID) -> bool:
        with self._engine.connect() as conn:
            active = conn.execute(
                text("SELECT status = 'active' FROM tenants WHERE id = :id"), {"id": tenant_id}
            ).scalar_one_or_none()
        return bool(active)

    def _one_user(
        self, engine: Engine, where: str, params: dict[str, object]
    ) -> UserRecord | None:
        with engine.connect() as conn:
            row = conn.execute(text(f"{_USER_SELECT} WHERE {where}"), params).one_or_none()
        if row is None:
            return None
        return UserRecord(
            row.id,
            row.email,
            row.password_hash,
            row.acl_version,
            row.tenant_id,
            self._tenant_active(row.tenant_id),
            row.role,
            bool(row.disabled),
        )

    def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        return self._one_user(self._db.for_user(user_id), "u.id = :id", {"id": user_id})

    def get_user_by_email(
        self, email: str, tenant_id: uuid.UUID = CUBEGLE_TENANT_ID
    ) -> UserRecord | None:
        return self._one_user(
            self._db.for_tenant(tenant_id),
            "lower(u.email) = :email AND u.tenant_id = :tid",
            {"email": normalize_email(email), "tid": tenant_id},
        )

    def tenant_id_for_slug(self, slug: str) -> uuid.UUID | None:
        with self._engine.connect() as conn:
            found = conn.execute(
                text("SELECT id FROM tenants WHERE slug = :slug"), {"slug": slug}
            ).scalar_one_or_none()
        return found if isinstance(found, uuid.UUID) else None

    def allowed_origins(self) -> frozenset[str]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text("SELECT DISTINCT unnest(allowed_origins) FROM tenants WHERE status = 'active'")
            ).scalars()
            return frozenset(str(o) for o in rows)

    def get_tenant(self, slug: str) -> TenantInfo | None:
        return self._tenant("slug = :v", slug)

    def get_tenant_by_widget_key(self, key: str) -> TenantInfo | None:
        return self._tenant("widget_key = :v", key)

    def _tenant(self, where: str, value: str) -> TenantInfo | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, slug, name, status, oidc_issuer, widget_key, allowed_origins, "
                    f"widget_title, widget_color FROM tenants WHERE {where}"
                ),
                {"v": value},
            ).one_or_none()
        if row is None:
            return None
        return TenantInfo(
            row.id,
            row.slug,
            row.name,
            row.status,
            row.oidc_issuer,
            row.widget_key,
            tuple(row.allowed_origins or ()),
            row.widget_title,
            row.widget_color,
        )

    def get_user_by_subject(self, tenant_id: uuid.UUID, subject: str) -> UserRecord | None:
        return self._one_user(
            self._db.for_tenant(tenant_id),
            "u.tenant_id = :tid AND u.oidc_subject = :sub",
            {"tid": tenant_id, "sub": subject},
        )

    def link_subject(self, user_id: uuid.UUID, subject: str) -> bool:
        # rag_app may update only this column (migration 0010), and only a NULL one is written.
        with self._db.for_user(user_id).begin() as conn:
            updated = conn.execute(
                text(
                    "UPDATE users SET oidc_subject = :sub "
                    "WHERE id = :id AND oidc_subject IS NULL RETURNING id"
                ),
                {"sub": subject, "id": user_id},
            ).first()
        return updated is not None

    def get_groups(self, user_id: uuid.UUID) -> frozenset[uuid.UUID]:
        with self._db.for_user(user_id).connect() as conn:
            rows = conn.execute(
                text("SELECT group_id FROM user_groups WHERE user_id = :id"), {"id": user_id}
            ).scalars()
            return frozenset(rows)
