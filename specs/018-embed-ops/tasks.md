# Tasks: Embeddable widget and production operations

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode.

## Phase 1: User Story 1 - Embed the chatbot (P1)

- [X] T001 [US1] Tenant lookup by widget key in `src/rag/access/base.py`, `src/rag/access/sql_store.py`, `src/rag/access/memory_store.py`, `src/rag/access/service.py`
- [X] T002 [US1] `/widget/config` and `/widget/frame` in `src/rag/api/widget_routes.py`, wired in `src/rag/api/main.py`
- [X] T003 [US1] `frontend/embed/widget.js`, `frontend/embed/frame.js`, `frontend/embed/embed.css`
- [X] T004 [US1] Demo page `frontend/embed-demo/index.html`; gateway `/widget.js`, `/embed/`, ports 8090/8091 in `nginx/nginx.conf`, `docker-compose.yml`; dev origin in `scripts/gen_synthetic_data.py`
- [X] T005 [US1] Security tests FR-002, FR-003 in `tests/security/test_widget_security.py`
- [X] T006 [US1] Live check of the demo pages; commit and tag `saas-p4`

## Phase 2: User Story 2 - Run it safely (P1)

- [ ] T007 [US2] Commented certbot block in `nginx/nginx.conf`; `docs/DEPLOY.md`
- [ ] T008 [US2] `backup` service and `scripts/backup.sh`, `scripts/restore.ps1`; restore drill on a temp DB
- [ ] T009 [US2] `/healthz/deep` in `src/rag/api/main.py`; healthchecks on every service and `uptime-kuma` in `docker-compose.yml`
- [ ] T010 [US2] Smoke test FR-008 in `tests/integration/test_widget_smoke.py`; commit and tag `saas-p5`

## Phase 3: User Story 3 - Legal (P2)

- [ ] T011 [US3] `docs/legal/terms-of-service.md`, `privacy-policy.md`, `data-processing-agreement.md`, `subprocessors.md`; `/legal/` in `nginx/nginx.conf`; footer links in `frontend/website/src/Login.tsx` and `frontend/embed/frame.js`
- [ ] T012 Docs `docs/MANUAL_TESTING.md`, product brief; mark Implemented; commit and tag `saas-p6`

## Dependencies

T001 → T002 → T003 → T004 → T005 → T006 → T007 → T008 → T009 → T010 → T011 → T012.
