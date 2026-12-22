# Tasks: A separate database per tenant

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode.

## Phase 1: Foundational

- [X] T001 Migration `src/rag/shared/db/migrations/versions/0013_database_per_tenant.py` (`database_name`, `user_directory`, widget policy)
- [X] T002 Router `TenantDatabases` in `src/rag/shared/db/tenants.py`; `user_session` and `app_databases` in `src/rag/shared/db/__init__.py`

## Phase 2: User Story 1 - Each company's data lives in its own database (P1)

- [X] T003 [US1] Users and groups from the tenant DB, tenants from the directory: `src/rag/access/sql_store.py`
- [X] T004 [US1] Admin on the tenant DB, widget in the directory, new users in the directory: `src/rag/admin/sql_store.py`
- [X] T005 [US1] SQL route, assistant, history, API wiring and health: `src/rag/sql/executor.py`, `src/rag/sql/service.py`, `src/rag/assistant/factory.py`, `src/rag/history/service.py`, `src/rag/api/main.py`, `src/rag/shared/settings.py`
- [X] T006 [US1] Ingestion writes to the tenant DB as `rag_ingest_<slug>`: `src/rag/ingestion/service.py`, `src/rag/ingestion/settings.py`

## Phase 3: User Story 2 - A company's login opens only its own database (P1)

- [X] T007 [US2] Compose mounts (`api`: app passwords; `worker`: ingest passwords) in `docker-compose.yml`; `secrets/` git-ignored
- [X] T008 [US2] Security tests `tests/security/test_database_per_tenant.py`; FR-006 in `tests/security/test_ingest_credentials.py`

## Phase 4: User Story 3 - A new company in one command (P2)

- [X] T009 [US3] `src/rag/shared/db/provision.py` and `scripts/tenant_db.py` (`create`, `move`, `verify`, `purge`)

## Phase 5: Polish

- [X] T010 Live: back up, migrate to 0013, create + move + verify + purge `cubegle` and `acme`, restart api + worker
- [X] T011 Docs (`docs/product-brief.md`, `docs/MANUAL_TESTING.md`); full suite; live smokes
