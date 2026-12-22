# Tasks: Multi-tenancy

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode: one security test file + one smoke test.

## Phase 1: Setup

- [X] T001 Tag `pre-saas`, branch `015-saas-ready`, dump the live DB to `backups/pre-saas.dump` (git-ignored) in `.gitignore`
- [X] T002 [P] Add the fixed Cubegle tenant id in `src/rag/shared/tenancy.py` and export it from `src/rag/shared/__init__.py`

## Phase 2: Foundational

- [X] T003 Write migration `src/rag/shared/db/migrations/versions/0009_tenants.py` (plan.md Data model: tenants table, tenant_id columns with `app_row_tenant()` default, new unique keys, composite FKs, tenant functions, rewritten policies, table_catalog RLS, working downgrade)
- [X] T004 Add `tenant_id` to `User`/`UserRecord` and tenant-aware lookups in `src/rag/access/base.py`, `src/rag/access/sql_store.py`, `src/rag/access/memory_store.py`; refuse suspended tenants in `src/rag/access/service.py`

## Phase 3: User Story 1 - Each company sees only its own knowledge (P1)

**Independent test**: an Acme user gets only Acme citations and "couldn't find" for Cubegle content.

- [X] T005 [P] [US1] Add `c.tenant_id = :tid` to every query in `src/rag/retrieval/pg_search.py`
- [X] T006 [P] [US1] Filter the catalog by tenant in `src/rag/sql/catalog.py`
- [X] T007 [P] [US1] Put the tenant in the cache prefix in `src/rag/cache/redis_cache.py`
- [X] T008 [US1] Accept optional `tenant` in `POST /auth/login` and return it from `/auth/me` in `src/rag/api/main.py`
- [X] T009 [US1] Write Acme (users, groups, documents with canaries, leave rows, manifest) in `scripts/gen_synthetic_data.py`

## Phase 4: User Story 2 - Isolation holds even if one layer has a bug (P1)

- [X] T010 [US2] Security tests for FR-003 – FR-009, FR-011, FR-012 in `tests/security/test_tenant_isolation.py`

## Phase 5: User Story 3 - Operator adds a company's documents (P2)

- [X] T011 [US3] `--tenant <slug>` in `src/rag/ingestion/__main__.py` and `run_sync(tenant=...)` in `src/rag/ingestion/service.py` (local connector on `data/tenants/<slug>/raw`)
- [X] T012 [US3] Set `app.tenant_id` on the ingest connection and scope reads/upserts by tenant in `src/rag/ingestion/sql_store.py`

## Phase 6: Polish

- [X] T013 Smoke test (FR-001, FR-002, FR-010) in `tests/integration/test_tenancy_smoke.py`
- [X] T014 Apply the migration to the live DB, re-sync both tenants, run the gateway smoke; update `docs/MANUAL_TESTING.md` and `docs/product-brief.md`
- [X] T015 Run `uv run ruff check . && uv run mypy src` and the touched test files; commit and tag `saas-p1`

## Dependencies

T001 → T002 → T003 → T004 → (T005, T006, T007 in parallel) → T008 → T009 → T010; T011/T012 after T003; T013–T015 last.

## Implementation strategy

MVP = Phases 1–4 (isolation proven); Phase 5 adds per-tenant sync.
