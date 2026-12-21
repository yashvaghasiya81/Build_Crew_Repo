# Tasks: Admin panel per tenant

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode.

## Phase 1: Foundational

- [X] T001 Migration `src/rag/shared/db/migrations/versions/0011_admin.py` (plan.md Data model: users.role, users.disabled, document_uploads, rag_admin, policies, grants)
- [X] T002 `User.role`, `UserRecord.role/disabled`; disabled users refused in `src/rag/access/base.py`, `src/rag/access/sql_store.py`, `src/rag/access/memory_store.py`, `src/rag/access/service.py`; `/auth/me` returns `role` in `src/rag/api/main.py`
- [X] T003 Seed: alice and erin are admins in `scripts/gen_synthetic_data.py`

## Phase 2: User Story 1 - Manage people and groups (P1)

- [X] T004 [US1] Module `src/rag/admin/` (`__init__.py`, `base.py`, `sql_store.py` as rag_admin with tenant filter, `service.py` with last-admin and self-disable rules, acl_version bumps)
- [X] T005 [US1] Routes users and groups in `src/rag/api/admin_routes.py`, wired in `src/rag/api/main.py` with the admin dependency

## Phase 3: User Story 2 - Members and other companies get nothing (P1)

- [X] T006 [US2] Security tests FR-001, FR-002, FR-003, FR-005, FR-008 in `tests/security/test_admin_security.py`

## Phase 4: User Story 3 - Manage documents (P2)

- [X] T007 [US3] Document list, upload (queue) and delete in `src/rag/admin/sql_store.py` and `src/rag/api/admin_routes.py`
- [X] T008 [US3] `UploadConnector` in `src/rag/ingestion/connectors/upload.py`; `upload` source in `src/rag/ingestion/service.py` (status marking), `src/rag/ingestion/__main__.py`, worker cron in `src/rag/ingestion/worker.py`
- [X] T009 [US3] Upload body limit `location = /api/admin/documents` in `nginx/nginx.conf`

## Phase 5: User Story 4 - Widget settings and usage (P2)

- [X] T010 [US4] Widget and usage routes in `src/rag/api/admin_routes.py`
- [X] T011 [US4] Tenant-aware CORS in `src/rag/api/cors.py`, used by `src/rag/api/main.py`

## Phase 6: Website

- [X] T012 Admin page with Users, Groups, Documents, Widget, Usage tabs in `frontend/website/src/admin/AdminPage.tsx`, `frontend/website/src/admin/admin.css`; route and header link in `frontend/website/src/App.tsx`, API calls in `frontend/website/src/admin/adminApi.ts`

## Phase 7: Polish

- [X] T013 Smoke test (FR-004, FR-006, FR-007, FR-009, FR-010, FR-011) in `tests/integration/test_admin_smoke.py`
- [X] T014 Migrate live DB, re-seed, run upload sync, verify admin flows and 403 live; `docs/MANUAL_TESTING.md`
- [X] T015 ruff + mypy + touched tests; commit and tag `saas-p3`

## Dependencies

T001 → T002 → T003 → T004 → T005 → T006 → (T007, T010, T011) → T008 → T009 → T012 → T013 → T014 → T015.
