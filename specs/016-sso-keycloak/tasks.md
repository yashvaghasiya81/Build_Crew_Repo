# Tasks: Single sign-on with Keycloak

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode.

## Phase 1: Setup

- [X] T001 Self-signed certificate scripts `scripts/make_dev_cert.ps1` and `scripts/make_dev_cert.sh`; git-ignore `nginx/certs/` in `.gitignore`
- [X] T002 [P] Keycloak realms `keycloak/realms/cubegle.json` and `keycloak/realms/acme.json` (plan.md Data model)

## Phase 2: Foundational

- [X] T003 Migration `src/rag/shared/db/migrations/versions/0010_oidc.py` (plan.md Data model: users.oidc_subject, nullable password_hash, grant)
- [X] T004 Settings `auth_password_login`, `oidc_client_id`, `keycloak_public_url`, `keycloak_internal_url` in `src/rag/shared/settings.py`
- [X] T005 `TenantInfo`, store methods `get_tenant`, `get_user_by_subject`, `link_subject` in `src/rag/access/base.py`, `src/rag/access/sql_store.py`, `src/rag/access/memory_store.py`

## Phase 3: User Story 1 - Sign in with the company account (P1)

- [X] T006 [US1] `OidcVerifier` in `src/rag/access/oidc.py`, exported from `src/rag/access/__init__.py`
- [X] T007 [US1] `AccessService.oidc_login` in `src/rag/access/service.py`
- [X] T008 [US1] Routes `/auth/oidc/exchange`, `/auth/sso/config`, `/auth/config` and the password flag in `src/rag/api/main.py`
- [X] T009 [US1] Static PKCE sign-in page `frontend/sso/login.html` and `frontend/sso/sso.js`
- [X] T010 [US1] Website: company field, "Sign in with SSO" popup, password form only when enabled in `frontend/website/src/Login.tsx` and `frontend/website/src/api.ts`

## Phase 4: User Story 2 - A forged or foreign sign-in gets nothing (P1)

- [X] T011 [US2] Security tests FR-003 – FR-007 in `tests/security/test_oidc_security.py`

## Phase 5: User Story 3 - Secure connection (P1)

- [X] T012 [US3] HTTPS on 443, 80 → 443 redirect, `/kc/` and `/sso/` locations in `nginx/nginx.conf`
- [X] T013 [US3] `keycloak-db-init` and `keycloak` services, cert mount, API OIDC env in `docker-compose.yml`

## Phase 6: Polish

- [X] T014 Smoke test (FR-008, FR-009) in `tests/integration/test_oidc_smoke.py`
- [X] T015 Bring up Keycloak + HTTPS live, sign in through SSO for both tenants (scripts/sso_smoke.py runs the same PKCE flow; a manual browser pass is listed in docs/MANUAL_TESTING.md), gateway smoke over HTTPS; update `scripts/gw_smoke.py` default, `docs/MANUAL_TESTING.md`
- [X] T016 ruff + mypy + touched tests; commit and tag `saas-p2`

## Dependencies

T001–T005 → T006 → T007 → T008 → (T009, T010, T011 in parallel) → T012 → T013 → T014 → T015 → T016.
