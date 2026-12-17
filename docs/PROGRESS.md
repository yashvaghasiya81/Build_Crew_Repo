# Build_Crew — Progress Tracker

Where the build stands right now. Update this file in the same PR as the work it describes.
The plan itself lives in `docs/plans/PLAN_v4.md`; this file only tracks progress against it.

**Last updated:** 2026-12-17 · **Current phase:** 1 (Foundation)

## At a glance

| Phase | What | Owner | Status |
|---|---|---|---|
| 0 | Scaffold, Docker, CI, team setup | Yash | ✅ Done (PR #3 merged) |
| 1a | `shared/`: settings, DB, migrations, roles, RLS, audit, logging | Yash | ✅ Done (PRs #4, #5 merged) |
| 1b | `access/` + `api/`: JWT login, current user, `/auth/login` | Teammate | 🟡 Assigned |
| 2 | Ingestion + synthetic data | — | ⬜ Not started |
| 3 | Document route end to end (retrieval, routing, generation, cache, guardrail, widget) | — | ⬜ Not started |
| 4 | SQL route + "both" route | — | ⬜ Not started |
| 5 | Evals + CI gate (canary-leak count = 0) | — | ⬜ Not started |

Legend: ✅ done · 🟡 in progress · ⬜ not started · 🔴 blocked

## Open PRs and branches

| Branch | What | Status |
|---|---|---|
| `feature/shared-settings` | `shared/settings.py` + data-policy guard | ✅ PR #4 merged, CI passed |
| `feature/shared-foundation` | DB foundation | ✅ PR #5 merged, CI passed |
| `docs/progress-tracker` | This file | PR to open |
| `feature/access-auth` | Task 2 (teammate) | Assigned |

## Phase 0 — Setup ✅

- [x] Repo scaffold, `pyproject.toml`, `uv.lock`, CI (ruff, mypy, pytest, security tests)
- [x] Docker on D: drive; only project images kept (pgvector Postgres, Redis, pgAdmin)
- [x] Postgres + pgvector and Redis running on the host (192.168.1.11)
- [x] pgAdmin at http://localhost:5050 (host only)
- [x] Firewall rules for 5432/6379 (Private network, local subnet only); teammate connection verified
- [x] `uv` installed on D:
- [x] Windows Postgres service stopped and set to Manual (freed port 5432)

## Phase 1 — Foundation 🟡

### 1a. `shared/` (Yash) ✅
- [x] `settings.py`: env settings; `JWT_SECRET` ≥ 32 chars; `DATA_MODE` synthetic|real
- [x] `data_policy.py`: refuse to start with real data + a `synthetic_only` model
- [x] `db/`: engine, `user_session()` sets `app.user_id` per transaction
- [x] Migration `0001`: users, groups, user_groups, documents, chunks (vector + HNSW, tsvector,
      ACL arrays + GIN), table_catalog, leave_records, audit_log
- [x] Roles: `rag_owner` (superuser, migrations only), `rag_app`, `rag_reader` (no superuser, no BYPASSRLS)
- [x] RLS enabled + forced on documents, chunks, leave_records; groups loaded from DB per query
- [x] `audit.py`, `logging.py` (structlog JSON)
- [x] Migration applied to the host DB
- [x] Merged: PR #4 (settings), PR #5 (DB foundation); CI green on both

### 1b. `access/` + `api/` (teammate)
- [ ] `AuthProvider` + `UserGroupStore` Protocols, in-memory store
- [ ] `local_jwt.py`: identity from `sub` only, 15-min expiry, `jti` revocation in Redis
- [ ] `service.current_user()` loads groups from the store every call
- [ ] `api/main.py`: `/healthz`, `/auth/login`, `/auth/logout`, `current_user` dependency
- [ ] Call `enforce_data_policy()` at app startup
- [ ] SQL-backed `UserGroupStore` (after 1a merges)
- [ ] Security tests: 401 cases, group claims ignored, group removal takes effect

## Tests (last run 2026-12-17, local and CI)

| Suite | Result |
|---|---|
| ruff, mypy (strict) | pass |
| all tests | 47 passed (CI: green on PRs #4, #5) |
| `tests/security` alone | 26 passed |

## Decisions log

| Date | Decision | Why |
|---|---|---|
| 2026-12-17 | Superuser is `rag_owner`; app connects as `rag_app` | Postgres skips RLS for superusers |
| 2026-12-17 | RLS policies read `app.user_id`; no user ⇒ no rows | Fail closed if the app forgets to set the user |
| 2026-12-17 | `rag_reader` reads data tables only (no users, no chunks) | SQL route can't leak password hashes or documents |
| 2026-12-17 | DB tests use a throwaway `rag_test` DB; CI fails if they would skip | Security tests must actually run in CI |
| 2026-12-17 | Phase 1 split: `shared/` (Yash) and `access/`+`api/` (teammate) | Parallel work, no overlapping files |

## Known issues / to do

- Running tests creates `rag_app` without a password (roles are cluster-wide). If the host DB is
  rebuilt after tests ran, set it again: `ALTER ROLE rag_app PASSWORD 'changeme'`.
- `.env.example` has local edits that are not committed yet (Yash to review and commit).
- `configs/models.yaml` model ids are still `TBD`; pick them before Phase 3 (first LLM call).
- `enforce_data_policy()` is not called at startup yet; it goes in `api/main.py` (Task 1b).
- `changeme` passwords and Redis without a password are hackathon-only; change before real data.
- Phase 4: SQL function deny-list at DB level (revoke `pg_sleep` etc.) not done yet.
