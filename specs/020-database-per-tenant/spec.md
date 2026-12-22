# Feature Specification: A separate database per tenant

**Feature Branch**: `isolation`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "Make it two: everything of a tenant in its own database: its users, tables, embeddings,
documents, everything. One rag_owner, and per company its own database."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Each company's data lives in its own database (Priority: P1)

Cubegle's users, groups, documents, chunks and vectors, leave records, chat history, uploads and audit log are in the
database `rag_cubegle`; Acme's in `rag_acme`. The existing database `rag_assistant` becomes the directory: it keeps the
list of companies (login and widget settings, which database each one uses) and which company each user belongs to,
and no company data.

**Independent Test**: after the move, `rag_assistant` holds no user, document or chunk; alice's answers come from
`rag_cubegle`, erin's from `rag_acme`, and everything works as before.

**Acceptance Scenarios**:

1. **Given** the move is done, **When** alice asks the leave policy, **Then** the answer cites Cubegle's document, read
   from `rag_cubegle`.
2. **Given** an Acme user, **When** they ask a Cubegle-only question, **Then** "couldn't find", as before.
3. **Given** an admin uploads a file, **Then** its document and chunks are written to that admin's company database.

### User Story 2 - A company's database login opens only its own database (Priority: P1)

Each company database has its own logins (`rag_app_<slug>`, `rag_ingest_<slug>`). Acme's login cannot even connect to
Cubegle's database, nor to the directory or any other database on the server: only its own.

### User Story 3 - A new company gets its own database with one command (Priority: P2)

`scripts/tenant_db.py create <slug>` creates the database, its tables (all migrations), its logins and stores their
generated passwords in git-ignored files.

### Edge Cases

- A company whose `database_name` is empty still uses the directory database (the shared model, used by tests and as
  rollback).
- A user missing from the directory is looked up in the directory database, which holds no users: refused like an
  unknown user.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: THE SYSTEM SHALL keep, in the directory database, each tenant's database name and a map from user id to
  tenant, and no tenant data once that tenant has been moved. — *Test*: live check (`scripts/tenant_db.py verify`)
- **FR-002**: WHEN a request is served for a user, THE SYSTEM SHALL run every query of that user (search, SQL route,
  history, audit, admin, uploads) on that user's tenant database, found from the directory, never on another tenant's.
  — *Test*: `tests/security/test_database_per_tenant.py::test_each_user_is_served_from_their_own_database`
- **FR-003**: THE SYSTEM SHALL give each tenant database its own login roles, and IF a tenant's login connects to
  any database other than its own (another tenant's, the directory, or any other database on the server), THEN
  Postgres SHALL refuse the connection. — *Test*:
  `tests/security/test_database_per_tenant.py::test_tenant_login_cannot_open_another_tenants_database`
- **FR-004**: THE SYSTEM SHALL keep company settings (login, widget key, allowed websites, title, colour, status) in
  the directory database only, and IF an admin changes widget settings, THEN only their own tenant's row SHALL change
  (app filter AND a restrictive row policy). — *Test*: `tests/security/test_database_per_tenant.py::test_rag_app_updates_only_its_own_tenants_widget`
- **FR-005**: WHEN ingestion syncs a tenant, THE SYSTEM SHALL write its documents and chunks to that tenant's database
  with that tenant's ingest login. — *Test*: live check (`scripts/admin_smoke.py`)
- **FR-006**: THE SYSTEM SHALL keep the tenant app passwords readable only by the API and the tenant ingest passwords
  only by the ingestion worker (spec 002 FR-066). — *Test*:
  `tests/security/test_ingest_credentials.py::test_only_the_worker_service_holds_ingest_credentials`
- **FR-007**: THE SYSTEM SHALL provide `scripts/tenant_db.py` with `create`, `move`, `verify` and `purge` for one
  tenant, and `move` SHALL copy every row of that tenant unchanged. — *Test*: live check (`verify`: equal row counts)

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant | Requirements | Test |
|---|---|---|---|
| 1 | Identity from the JWT `sub`; tenant and groups from the DB | FR-002 (tenant from the directory, user row from the tenant DB) | `test_database_per_tenant.py::test_each_user_is_served_from_their_own_database` |
| 3 | App filter AND RLS | FR-002, FR-003 (unchanged inside each database; a separate database on top) | `test_database_per_tenant.py::test_tenant_login_cannot_open_another_tenants_database` |
| 6 | "No access" = "no data" | FR-002 (a user without a directory row finds nothing) | `test_database_per_tenant.py::test_each_user_is_served_from_their_own_database` |

### Data Policy

Unchanged: only synthetic data while `DATA_MODE=synthetic`.

### Key Entities

- **Directory database** (`rag_assistant`): `tenants` (+ `database_name`), `user_directory` (user id → tenant id).
- **Tenant database** (`rag_<slug>`): the full schema, holding only that tenant's rows.

## Success Criteria *(mandatory)*

- All tests pass; every live check passes after the move; `rag_assistant` holds no tenant data.

## Assumptions

- One Postgres server; one database per tenant (not one server per tenant).
- The Keycloak database is unchanged.
