# Tasks: Instant ingestion of admin uploads

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode.

## Phase 1: Foundational

- [X] T001 Migration `src/rag/shared/db/migrations/versions/0012_upload_processing.py` (status `processing`)
- [X] T002 `IngestSettings.database_url()` with `INGEST_DB_HOST` in `src/rag/ingestion/settings.py`; use it in `src/rag/ingestion/service.py`; `tenant_slug()`

## Phase 2: User Story 1 - An upload is ready in seconds (P1)

- [X] T003 [US1] `UploadConnector` marks `processing` and records outcomes in `src/rag/ingestion/connectors/upload.py`
- [X] T004 [US1] Worker: per-tenant job, retry when busy, model warm-up, uploads-only mode in `src/rag/ingestion/worker.py`
- [X] T005 [US1] API enqueues the job after an upload: `src/rag/api/upload_jobs.py`, `src/rag/api/admin_routes.py`, `src/rag/api/main.py`
- [X] T006 [US1] Admin page polls while pending/processing, new message, in `frontend/website/src/admin/AdminPage.tsx`

## Phase 3: User Story 2 - The ingestion login stays out of the API (P1)

- [X] T007 [US2] Compose service `worker` (+ `hf_cache` volume) in `docker-compose.yml`
- [X] T008 [US2] Security test FR-006 in `tests/security/test_ingest_credentials.py`; spec 002 FR-066 wording

## Phase 4: Polish

- [X] T009 Docs: `docs/MANUAL_TESTING.md`, worker docstring; full suite; live checks
