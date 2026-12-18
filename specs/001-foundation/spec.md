# Feature Specification: Foundation (settings, database isolation, identity)

**Feature Branch**: `feature/shared-settings`, `feature/shared-foundation`, `feature/access-auth` (merged: PRs #4, #5, #6)

**Created**: 2026-12-17

**Status**: Implemented

**Backfill**: yes (written after the code was built, so it has no plan.md or tasks.md; later specs refer to its requirements)

**Input**: `docs/product-brief.md`, roadmap row `001-foundation`.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A user only ever sees their own and their groups' data (Priority: P1)

Alice (in group `hr`) and Bob (no groups) use the same database. Whatever query the app runs,
Alice sees her private documents plus HR documents, and Bob sees only his own. This holds even if
the app forgets to filter, because the database enforces it too.

**Why this priority**: It is the core promise of the product. Every later route depends on it.

**Independent Test**: `uv run pytest tests/security/test_db_isolation.py`

**Acceptance Scenarios**:

1. **Given** Alice is in `hr`, **When** she reads `documents`/`chunks` as `rag_app`, **Then** she gets exactly alice-private and hr-policy.
2. **Given** no user is set on the transaction, **When** any query runs, **Then** it returns no rows.

---

### User Story 2 - Logging in and staying logged in safely (Priority: P1)

A user logs in with email and password, gets a 15-minute token, and can log out. A stolen, forged,
expired or revoked token gets the same 401 as no token at all.

**Why this priority**: Identity is the input to every access check.

**Independent Test**: `uv run pytest tests/security/test_auth_security.py`

**Acceptance Scenarios**:

1. **Given** valid credentials, **When** the user calls `/auth/login`, **Then** they get a token whose `sub` is their user id and which carries no groups.
2. **Given** a token, **When** the user calls `/auth/logout`, **Then** that token (and only that one) is rejected afterwards.

---

### User Story 3 - The app refuses unsafe configuration (Priority: P2)

**Why this priority**: Stops real data reaching free-tier LLMs by mistake.

**Independent Test**: `uv run pytest tests/security/test_settings_security.py tests/security/test_data_policy.py`

**Acceptance Scenarios**:

1. **Given** `DATA_MODE=real` and a `synthetic_only` model mapped to a task, **When** the app starts, **Then** it refuses to start.

### Edge Cases

- Unknown user id on the transaction: no rows (not an error).
- A group is removed in the DB while the user holds a valid token: takes effect on the next request.
- A user is deleted while holding a valid token: 401 on the next request.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

| ID | Requirement | Test |
|---|---|---|
| FR-001 | THE SYSTEM SHALL reject a `JWT_SECRET` shorter than 32 characters at startup. | `tests/security/test_settings_security.py::test_short_jwt_secret_is_rejected` |
| FR-002 | IF `DATA_MODE=real` and any task maps to a `synthetic_only` model, THEN THE SYSTEM SHALL refuse to start. | `…/test_settings_security.py::test_real_data_with_synthetic_only_model_refuses_to_start` |
| FR-003 | IF a model in `configs/models.yaml` has no `data_class`, THEN THE SYSTEM SHALL treat it as `synthetic_only`. | `…/test_settings_security.py::test_model_without_data_class_is_treated_as_unsafe` |
| FR-004 | THE SYSTEM SHALL map every task to a primary and a fallback model with a valid `data_class`. | `tests/security/test_data_policy.py::test_every_task_has_primary_and_fallback`, `::test_every_model_declares_a_valid_data_class` |
| FR-005 | THE SYSTEM SHALL connect as roles that are not superuser and cannot bypass RLS. | `tests/security/test_db_isolation.py::test_roles_cannot_bypass_rls` |
| FR-006 | THE SYSTEM SHALL force RLS on `documents`, `chunks` and `leave_records`, including for the table owner. | `…/test_db_isolation.py::test_rls_is_forced_even_for_the_owner` |
| FR-007 | WHEN a user reads documents or chunks, THE SYSTEM SHALL return only rows where the user is in `allowed_users` or shares a group in `allowed_groups`. | `…/test_db_isolation.py::test_user_sees_only_own_and_group_rows` |
| FR-008 | IF no user, or an unknown user, is set on the transaction, THEN THE SYSTEM SHALL return no rows. | `…/test_db_isolation.py::test_no_user_set_means_no_rows`, `::test_unknown_user_sees_nothing` |
| FR-009 | WHEN `rag_reader` reads `leave_records`, THE SYSTEM SHALL return only the current user's rows. | `…/test_db_isolation.py::test_sql_reader_sees_only_own_leave_records` |
| FR-010 | IF `rag_app`/`rag_reader` attempt a write or a table outside their grants, THEN THE SYSTEM SHALL deny it. | `…/test_db_isolation.py::test_role_lacks_privilege` |
| FR-011 | WHEN a user's group membership changes in the DB, THE SYSTEM SHALL apply it on the next request (DB and API). | `…/test_db_isolation.py::test_removed_group_takes_effect_on_next_request`, `tests/security/test_auth_security.py::test_removed_group_takes_effect_on_next_request`, `::test_added_group_takes_effect_on_next_request` |
| FR-012 | WHEN a user logs in, THE SYSTEM SHALL issue a token with `sub` = user id, a `jti`, a ≤15-minute expiry and no group claims. | `…/test_auth_security.py::test_valid_token_is_accepted`, `::test_issued_token_carries_no_groups` |
| FR-013 | IF a token is missing, malformed, expired, wrongly signed, `alg=none`, missing a claim, has a non-UUID `sub`, or names an unknown/deleted user, THEN THE SYSTEM SHALL return 401. | `…/test_auth_security.py::test_missing_token_is_401` … `::test_deleted_user_token_is_401_on_next_request` |
| FR-014 | WHEN a user logs out, THE SYSTEM SHALL revoke that token's `jti` and no other token. | `…/test_auth_security.py::test_revoked_token_is_401_after_logout`, `::test_logout_revokes_only_that_token` |
| FR-015 | IF authentication fails for any reason, THEN THE SYSTEM SHALL return an identical response (no hint which check failed). | `…/test_auth_security.py::test_all_401s_look_identical`, `::test_wrong_password_and_unknown_email_look_identical` |
| FR-016 | THE SYSTEM SHALL write one audit record per request (user, route, chunk/document ids, SQL, model, guardrail actions, latency). | `tests/integration/test_audit.py::test_app_role_writes_one_audit_record_per_request` |

### Security Invariants Touched

| # | Invariant (`.claude/rules/security.md`) | Requirement(s) |
|---|---|---|
| 1 | Identity from JWT `sub` only; groups from DB every request | FR-011, FR-012, `test_fake_groups_claim_is_ignored` |
| 3 | `chunks` filtered by ACL arrays AND RLS | FR-005 – FR-008 (DB layer; the app-query layer arrives in `retrieval/`, Phase 3) |
| 4 | Generated SQL runs as `rag_reader` with `app.user_id` | FR-009, FR-010 (role and RLS; validator arrives in `sql/`, Phase 4) |
| 6 | "No access" looks like "no data" | FR-008, FR-015 |

### Data Policy

- Data used: synthetic only (test fixtures).
- LLM calls made: none.

### Key Entities

- **User**: id, email, password hash, `acl_version`.
- **Group** / **UserGroup**: group membership, loaded from the DB on every request.
- **Document** / **Chunk**: content plus `allowed_users[]`/`allowed_groups[]`; chunks carry the embedding.
- **LeaveRecord**: example data table for the SQL route, owned by one user.
- **AuditLog**: one row per request.

## Success Criteria *(mandatory)*

- **SC-001**: `uv run pytest tests/security` passes standalone, and CI fails rather than skips when the DB tests can't run.
- **SC-002**: RLS is the layer doing the work: with RLS disabled on `chunks` (in a rolled-back transaction), `rag_app` with no user set sees all 3 test chunks; with it enabled, 0 (checked by hand on 2026-12-17).

## Assumptions

- Passwords `changeme` and Redis without auth are hackathon-only (see `SETUP.md`, Known issues).
- Function-level deny-list at the DB level (`pg_sleep` etc.) is out of scope here and belongs to Phase 4.
