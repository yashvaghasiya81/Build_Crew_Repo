# Implementation Plan: Multi-tenancy

**Branch**: `015-saas-ready` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

Add a `tenants` table and a `tenant_id` column on every data table (backfilled to `cubegle`), make every RLS policy
check the tenant, add the tenant to the app-side filters and the cache key, scope ingestion to one tenant, and seed a
fully synthetic second tenant `acme`. The tenant is always derived from the user's database row.

## Technical Context

**Modules touched**: `src/rag/shared/db/migrations/versions/0009_tenants.py` (new), `src/rag/shared/tenancy.py` (new:
default tenant id), `access/` (User.tenant_id, tenant-scoped lookup, suspended tenants), `retrieval/pg_search.py`,
`sql/catalog.py`, `cache/redis_cache.py`, `ingestion/` (`--tenant`), `api/main.py` (login `tenant`),
`scripts/gen_synthetic_data.py` (Acme).

**New dependencies**: None

**Storage**: new `tenants`; `tenant_id` on 11 tables. Roles: `rag_app` (reads), `rag_reader` (generated SQL),
`rag_ingest` (sync), owner (migration only).

**LLM tasks used**: None new.

## Constitution Check

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | Inv 1: tenant read from `users.tenant_id` in `SqlUserGroupStore` each request; RLS derives it from `app.user_id` via `users`. Inv 2: cache prefix `{tenant}:{user}:{acl_version}`. Inv 3: `c.tenant_id = :tid` in the app query AND `tenant_id = app_current_tenant()` in `chunks_acl`/`documents_acl`. Inv 4: `leave_records_owner` gains the tenant check; catalog filtered in query AND RLS. Inv 6: an Acme user simply has no visible Cubegle rows, so the reply is the normal "no data" reply. |
| II. Light testing | One file `tests/security/test_tenant_isolation.py` (one test per invariant touched) + one smoke `tests/integration/test_tenancy_smoke.py`. |
| III. Spec-anchored | Every FR maps to a task; security FRs carry `@pytest.mark.spec("015", ...)`. |
| IV. Module boundaries | Default tenant id lives in `shared/` (importable by all); modules still import each other via `__init__.py`. |
| V. Data policy | Acme is synthetic; `DATA_MODE=synthetic` unchanged. |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Where RLS gets the tenant | `app_current_tenant()` = `SELECT tenant_id FROM users WHERE id = app_current_user()` (SECURITY DEFINER) | The tenant can never disagree with the user: one setting (`app.user_id`) drives both, and nothing new has to be set in `user_session` or the SQL executor. Fails closed (NULL) with no user. | A separate `app.tenant_id` setting read by RLS: a second value the app could set inconsistently. |
| Tenant for ingestion and admin writes | `app.tenant_id` session setting, read by `app_session_tenant()`; `*_ingest_write` policies require `tenant_id = coalesce(app_session_tenant(), <cubegle>)` | `rag_ingest` has no user; the policy makes a sync physically unable to write another tenant's rows. | App-only filter for ingestion (one layer). |
| Column default for `tenant_id` | `app_row_tenant()` = current user's tenant, else `app.tenant_id`, else Cubegle | Existing inserts (audit, history, ingestion, test fixtures) keep working unchanged and land in the right tenant; RLS `WITH CHECK` still rejects a wrong one. | No default: every INSERT in the code base and tests would need editing. |
| Cubegle tenant id | Fixed `00000000-0000-0000-0000-000000000001` | Backfill, defaults and tests need a stable id. | Random id looked up by slug everywhere. |
| users/groups/user_groups isolation | Composite FKs `(tenant_id, user_id)`→users, `(tenant_id, group_id)`→groups; app queries filter by tenant; `email` unique per tenant | Cross-tenant membership is impossible at the DB layer; login stays possible (no RLS needed on `users` before a user is known). | RLS on users for `rag_app` (login has no user yet). |
| History app filter | Keep `user_id = :uid` (user ids are global UUIDs, so it already implies the tenant); add the tenant to the RLS policy | No API change in `history/`; the DB layer gets the explicit tenant check. | Threading tenant through every history call: redundant with a global user id. |
| Cubegle folder | Keep `data/raw` + `configs/sources.yaml`; other tenants use `data/tenants/<slug>/raw` (local connector only) | Nothing about today's Cubegle sync changes. | Moving Cubegle's data (breaks existing scripts and docs). |
| Password login with two tenants | `POST /auth/login` takes optional `tenant` (slug, default `cubegle`) | Same email in two tenants stays unambiguous; current clients unchanged. | Global unique email (blocks a real multi-company product). |

## Data model

- `tenants(id uuid PK, slug text UNIQUE CHECK slug ~ '^[a-z0-9-]{2,40}$', name text, oidc_issuer text UNIQUE NULL,
  widget_key text UNIQUE NOT NULL, allowed_origins text[] NOT NULL DEFAULT '{}', widget_title text, widget_color text
  CHECK '^#[0-9a-fA-F]{6}$', status text CHECK IN ('active','suspended'), created_at)`.
  Seeded: `cubegle` (fixed id) and `acme`.
- `tenant_id uuid NOT NULL REFERENCES tenants DEFAULT app_row_tenant()` on users, groups, user_groups, documents,
  chunks, leave_records, table_catalog, table_sources, audit_log, chat_conversations, chat_messages.
- Unique keys change: `users (tenant_id, lower(email))`, `groups (tenant_id, name)`,
  `documents (tenant_id, source, source_id)`, `table_catalog PK (tenant_id, table_name)`,
  `table_sources PK (tenant_id, source_id)`. `UNIQUE (tenant_id, id)` on users and groups for the composite FKs.
- Functions (schema `rag`): `app_current_tenant()`, `app_session_tenant()`, `app_row_tenant()`.
- Policies: `documents_acl`, `chunks_acl`, `leave_records_owner`, `chat_*_owner` gain
  `AND tenant_id = app_current_tenant()`; `*_ingest_write` gain the session-tenant check; `table_catalog` gets RLS
  (`rag_app` SELECT own tenant, `rag_ingest` write session tenant).
- Downgrade: drops the new policies/columns/table and restores the 0008 keys and policies (data kept).

## Interfaces

- `User` gains `tenant_id: uuid.UUID` (defaults to Cubegle, so in-memory test users still work).
- `UserGroupStore.get_user_by_email(email, tenant_id=CUBEGLE)`; `get_user` also returns the tenant and its status.
- `POST /auth/login {email, password, tenant?}`; `GET /auth/me` adds `tenant`.
- `python -m rag.ingestion sync [--tenant <slug>] [--source NAME]`; `--tenant` other than `cubegle` syncs
  `data/tenants/<slug>/raw` with the local connector.
- `scripts/gen_synthetic_data.py` also writes `data/tenants/acme/raw` and upserts Acme users/groups.

## How to verify

1. `docker exec build_crew-postgres-1 pg_dump …` backup exists (`backups/pre-saas.dump`).
2. `uv run alembic upgrade head` → `select slug from rag.tenants` gives `cubegle, acme`; all old rows have the Cubegle id.
3. `uv run python scripts/gen_synthetic_data.py` then `uv run python -m rag.ingestion sync` and
   `uv run python -m rag.ingestion sync --tenant acme`.
4. `uv run pytest tests/security/test_tenant_isolation.py -q` (on the temporary CI database).
5. Gateway smoke: Cubegle user gets the leave policy answer and leave days; Acme user asking a Cubegle-only question
   gets "couldn't find".
6. Rollback drill: `uv run alembic downgrade 0008` then `upgrade head` again.

## Source layout

```
src/rag/shared/db/migrations/versions/0009_tenants.py   new
src/rag/shared/tenancy.py                               new (CUBEGLE_TENANT_ID)
src/rag/access/{base,sql_store,memory_store,service}.py edited
src/rag/retrieval/pg_search.py  src/rag/sql/catalog.py  src/rag/cache/redis_cache.py  edited
src/rag/ingestion/{__main__,service,sql_store}.py       edited
scripts/gen_synthetic_data.py                           edited
tests/security/test_tenant_isolation.py  tests/integration/test_tenancy_smoke.py   new
```

## Complexity Tracking

None: no principle is bent.
