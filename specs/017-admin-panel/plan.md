# Implementation Plan: Admin panel per tenant

**Branch**: `015-saas-ready` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

Each tenant gets admins (`users.role`) who manage their own company's people, groups, documents, widget and usage
from a website page. Every admin query runs as a new database role `rag_admin` (the API switches to it with
`SET LOCAL ROLE`, like `rag_reader`), whose row policies allow only the admin's own tenant, and every admin query also
filters by tenant in the app. Uploads go into a queue table; the host ingestion worker ingests them with the existing
pipeline as `rag_ingest`, so no compose service ever holds the ingestion credentials (spec 002 FR-066).

## Technical Context

**Language/Version**: Python 3.12, TypeScript (React, Vite)
**Primary Dependencies**: FastAPI, SQLAlchemy, Alembic, `python-multipart` (already installed), arq
**Storage**: Postgres 16 + pgvector (migration 0011)
**Testing**: pytest, light mode: one security file + one smoke file
**Target Platform**: Docker compose (api, web, gateway); ingestion worker on the host
**Constraints**: invariants 1, 2, 3, 6; no new login role or password; gateway body limit stays 1 MB except the upload
route

## Constitution Check

| Principle | Status |
|---|---|
| Spec-driven, EARS, 3 files | Pass |
| Security invariants enforced in app AND database | Pass: `rag_admin` RLS + app tenant filter (FR-003) |
| Identity/groups/role from DB only | Pass (FR-001) |
| Light testing | Pass: `tests/security/test_admin_security.py`, `tests/integration/test_admin_smoke.py` |
| Synthetic data only to LLMs | Pass: no LLM calls added |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Admin DB access | NOLOGIN role `rag_admin`, granted to `rag_app`; the API does `set_config('app.user_id')` then `SET LOCAL ROLE rag_admin` per admin transaction | Same proven pattern as `rag_reader`; no new password in `.env`; RLS derives the tenant from the user | A login role with its own URL (new secret to distribute); owner connection (bypasses RLS) |
| RLS on users, groups, user_groups, tenants, audit_log | ENABLE (not FORCE) with permissive `*_service` policies `USING (true)` for rag_app, rag_reader, rag_ingest (their behaviour is unchanged, grants still limit them) and `*_admin` policies for rag_admin: `tenant_id = app_current_tenant()` | Adds the database layer for admins without changing any existing role's view; the owner (migrations, seed) is unaffected | FORCE (would break the seed and migrations); app-only filtering (violates "both layers") |
| documents for admins | permissive `documents_admin` (SELECT, DELETE) + RESTRICTIVE `documents_admin_tenant`, both TO rag_admin | `documents_acl` is TO PUBLIC, so the restrictive tenant policy is required; chunks go with the FK cascade | Grant on chunks (not needed) |
| Uploads | Table `document_uploads` (queue, bytea ≤ 10 MB) written by rag_admin; a new `UploadConnector` (source `upload`) reads it for one tenant inside `run_sync`; the worker runs an upload sync every minute; status pending → ingested / failed | Reuses parsing, chunking, embedding, ACL copy and `acl_version` bumps exactly; keeps ingest credentials out of compose | Ingest in the API (needs rag_ingest creds or duplicating the store); shared volume (API has no data mount) |
| Upload readers | Admin chooses user and group ids; the API checks each is in the tenant and stores their emails / group names, which the connector resolves like a manifest | Same fail-closed resolution as every other source | Storing ids (would bypass `resolve_users`) |
| Deleting documents | Upload documents: the API deletes the document row (chunks cascade) and the upload row, and bumps affected users' `acl_version`, in one transaction. Documents from other sources: 409 "managed by its source" | A synced file would come back on the next sync | Deleting synced files (silently reappear) |
| Disable | `users.disabled` boolean; `current_user`, login, refresh and SSO refuse a disabled user like an unknown one | Takes effect on the next request (tokens are checked against the DB each time) | Revoking tokens (no per-user list) |
| Role | `users.role` text CHECK in (admin, member), default member; loaded in the same `_USER_SELECT` | Invariant 1 | Keycloak roles (claims are ignored by design) |
| CORS | Subclass of Starlette `CORSMiddleware` overriding `is_allowed_origin`: static dev origins ∪ union of active tenants' `allowed_origins`, refreshed when older than 60 s; on a load error the last good set is kept | One middleware for preflight and simple requests | Per-request DB query (slow); `allow_origin_regex` (not data driven) |
| Upload size at the gateway | `location = /api/admin/documents` with `client_max_body_size 15m`; everything else stays 1 MB | 10 MB file + multipart overhead | Raising the global limit |
| Admin UI | `frontend/website/src/admin/AdminPage.tsx`, shown at `/admin` when `me.role === "admin"`; header link for admins | No router dependency needed | Separate admin app |

## Data model

Migration `0011_admin.py` (downgrade drops all of it):

- `users.role text NOT NULL DEFAULT 'member' CHECK (role IN ('admin','member'))`
- `users.disabled boolean NOT NULL DEFAULT false`
- `document_uploads`: `id uuid PK`, `tenant_id uuid NOT NULL DEFAULT app_row_tenant() REFERENCES tenants`,
  `filename text NOT NULL CHECK (filename ~ '^[A-Za-z0-9][A-Za-z0-9 ._-]{0,120}\.(md|txt|pdf|docx)$')`,
  `content bytea NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 10485760)`, `allowed_emails text[]`,
  `allowed_groups text[]`, `status text CHECK IN ('pending','ingested','failed') DEFAULT 'pending'`,
  `reason text`, `uploaded_by uuid`, `created_at`, `processed_at`; `UNIQUE (tenant_id, filename)`.
  Its document is `documents(source='upload', source_id='uploads/<filename>')`.
- Role `rag_admin` NOLOGIN NOINHERIT NOBYPASSRLS; `GRANT rag_admin TO rag_app`. Grants:
  `SELECT, INSERT, UPDATE(role, disabled, acl_version) ON users` (no `password_hash`, `oidc_subject`: column
  SELECT list excludes them); `SELECT, INSERT, DELETE ON groups, user_groups`;
  `SELECT(id, tenant_id, source, source_id, title, allowed_users, allowed_groups, updated_at), DELETE ON documents`;
  `SELECT, INSERT, DELETE ON document_uploads`; `SELECT, UPDATE(allowed_origins, widget_title, widget_color) ON
  tenants`; `SELECT(tenant_id, created_at, outcome) ON audit_log`; `EXECUTE` on `app_current_tenant()`,
  `app_current_user()`, `app_current_groups()`, `app_row_tenant()`.
- `rag_ingest`: `SELECT, UPDATE(status, reason, processed_at) ON document_uploads`, policy session tenant.
- `tenants.allowed_origins` stays `text[]`; values validated by the API (FR-009).

## Interfaces

All `/admin/*` need a valid app token of an **admin** (else 403 `{"detail":"Admins only."}`; 401 when signed out).
Ids of another tenant give the same 404 `{"detail":"Not found."}` as unknown ids.

| Route | Body / query | Reply |
|---|---|---|
| `GET /auth/me` | | adds `role` |
| `GET /admin/users` | | `[{id, email, role, disabled, groups:[id]}]` |
| `POST /admin/users` | `{email, role?}` | 201 user; 409 if the email exists in the tenant |
| `PATCH /admin/users/{id}` | `{role?, disabled?}` | user; 409 for self-disable / last admin |
| `GET /admin/groups` | | `[{id, name, members:[user id]}]` |
| `POST /admin/groups` | `{name}` (1–80 chars) | 201 group; 409 duplicate |
| `DELETE /admin/groups/{id}` | | 204, members' `acl_version` +1 |
| `PUT` / `DELETE /admin/groups/{id}/members/{user_id}` | | 204, that user's `acl_version` +1 |
| `GET /admin/documents` | | `[{id, kind: document\|upload, title, source, status, users:[id], groups:[id], updated_at}]` |
| `POST /admin/documents` | multipart `file`, `users` (ids, repeatable), `groups` (ids) | 202 `{id, status:"pending"}` |
| `DELETE /admin/documents/{id}` | | 204; 409 for a synced (non-upload) document |
| `GET` / `PUT /admin/widget` | `{allowed_origins[], title, color}` | `{..., widget_key, snippet}` |
| `GET /admin/usage` | `days` (1–90, default 30) | `[{day, questions, answered, no_answer, refused}]` |

Ingestion: `python -m rag.ingestion sync --source upload [--tenant <slug>]`; worker cron `upload_sync` every minute
(all active tenants with pending uploads).

## How to verify

1. Tests: `uv run pytest tests/security/test_admin_security.py tests/integration/test_admin_smoke.py -q`
   (needs `TEST_ADMIN_DATABASE_URL`).
2. Live: `alembic upgrade head`; re-run the seed (alice and erin become admins);
   `docker compose up -d api web gateway`.
3. Browser `https://<host>/admin` as alice: add `newbie@example.com`, add to group HR; upload a `.md` for HR;
   run `uv run --env-file .env.ingest python -m rag.ingestion sync --source upload` (or wait for the worker); the
   document shows "ingested"; an HR user asks about it and gets it cited; delete it → no longer cited.
4. As bob (member): `/admin` shows "not allowed"; `curl` any `/admin/*` → 403.
5. As erin (Acme admin): only Acme users, groups and documents; PATCH alice's id → 404.
6. Widget tab: add `http://localhost:5175`; within 60 s a preflight from that origin is allowed; a random origin not.
7. Rollback: `alembic downgrade 0010` and back up.

## Source layout

```text
src/rag/shared/db/migrations/versions/0011_admin.py
src/rag/access/{base,sql_store,memory_store,service}.py   # role, disabled
src/rag/admin/{__init__,base,sql_store,service}.py         # new module: AdminStore (rag_admin), AdminService
src/rag/api/main.py, src/rag/api/admin_routes.py, src/rag/api/cors.py
src/rag/ingestion/connectors/upload.py, service.py, worker.py, __main__.py
scripts/gen_synthetic_data.py                              # alice, erin → admin
nginx/nginx.conf                                           # upload body limit
frontend/website/src/admin/AdminPage.tsx (+ admin.css), App.tsx, api.ts
tests/security/test_admin_security.py, tests/integration/test_admin_smoke.py
```

## Complexity Tracking

| Addition | Why needed | Simpler alternative rejected because |
|---|---|---|
| New module `admin/` | Admin writes are a separate concern from per-request access checks | Putting them in `access/` would mix rag_admin writes into the read path |
| Upload queue table | Keeps ingestion credentials out of compose | Direct ingest in the API breaks spec 002 FR-066 |
