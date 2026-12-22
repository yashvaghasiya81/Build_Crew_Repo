# Feature Specification: Multi-tenancy (one deployment, many companies)

**Feature Branch**: `015-saas-ready`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "Multi-tenancy. A tenants table (id, slug, name, oidc_issuer, widget_key, allowed_origins,
widget_title, widget_color, status); tenant_id on every data table; existing data becomes tenant cubegle, plus a second
synthetic demo tenant acme. The tenant is loaded from the user's DB row, never a token claim. Every RLS policy also
checks the tenant, and the app queries filter by tenant too (both layers). Cache key includes the tenant. Ingestion
syncs per tenant. An Acme user never gets Cubegle chunks, SQL rows, cache entries, history or catalog entries, and
'no access' looks the same as 'no data'."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Each company sees only its own knowledge (Priority: P1)

The chatbot is sold to several companies from one deployment. A user of Acme signs in and asks questions; the answers
come only from Acme's documents and Acme's data rows. A Cubegle user keeps getting exactly the answers they got before.

**Why this priority**: without it the product cannot be sold to a second customer.

**Independent Test**: sign in as an Acme user, ask a question only a Cubegle document answers, and get the same
"couldn't find" reply as for a question nobody's documents answer; ask an Acme question and get an Acme answer.

**Acceptance Scenarios**:

1. **Given** Cubegle and Acme documents are ingested, **When** an Acme user asks "What is our leave policy?",
   **Then** the answer cites only Acme documents.
2. **Given** an Acme user, **When** they ask about a Cubegle-only document, **Then** the reply is identical to the
   reply for a question with no matching document anywhere.
3. **Given** an Acme user, **When** they ask "How many leave days did I take?", **Then** only their own Acme rows are
   counted.
4. **Given** the upgrade has run, **When** a Cubegle user asks the same questions as before the upgrade, **Then** the
   answers, citations and saved chats are unchanged.

### User Story 2 - Isolation holds even if one layer has a bug (Priority: P1)

The tenant check exists both in the application's queries and in the database's row-level security, so a mistake in
one of them never leaks another company's data.

**Acceptance Scenarios**:

1. **Given** the application's tenant filter is removed, **When** an Acme user's search runs, **Then** the database
   still returns no Cubegle rows.
2. **Given** the database policy alone is bypassed by a test, **When** the application filter runs, **Then** it still
   returns no Cubegle rows.

### User Story 3 - Operator adds a company's documents (Priority: P2)

The operator puts a company's files in that company's folder and syncs only that company.

**Acceptance Scenarios**:

1. **Given** files in Acme's folder, **When** the operator syncs tenant `acme`, **Then** only Acme documents are added,
   changed or removed; Cubegle's documents are untouched.

### Edge Cases

- The same email address exists in two companies: they are two separate users with separate access.
- A token issued for a user of one company never acts in another company: the company comes from the user's database
  row, not from anything in the request or token.
- A suspended company's users are refused exactly like an invalid sign-in.
- A sync for an unknown company slug fails before touching anything.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: THE SYSTEM SHALL keep a `tenants` table (id, slug, name, oidc_issuer, widget_key, allowed_origins,
  widget_title, widget_color, status) and a non-null `tenant_id` on users, groups, user_groups, documents, chunks,
  leave_records, table_catalog, table_sources, audit_log, chat_conversations and chat_messages. — *Test*: smoke
  (`tests/integration/test_tenancy_smoke.py`)
- **FR-002**: WHEN the upgrade runs, THE SYSTEM SHALL assign every existing row to tenant `cubegle`, and its downgrade
  SHALL return the schema to revision 0008 with the data intact. — *Test*: smoke (FR-001 test)
- **FR-003**: WHEN a request is authenticated, THE SYSTEM SHALL load the user's tenant from the user's database row on
  every request and never from a token claim or the request body. — *Test*:
  `tests/security/test_tenant_isolation.py::test_tenant_comes_from_db_row_not_request`
- **FR-004**: IF the user's tenant is not `active`, THEN THE SYSTEM SHALL refuse the request with the same 401 as an
  invalid token. — *Test*: `tests/security/test_tenant_isolation.py::test_suspended_tenant_gets_plain_401`
- **FR-005**: WHEN documents or chunks are searched or listed, THE SYSTEM SHALL filter by the user's tenant in the app
  query AND the row-level security policies SHALL also require `tenant_id = app_current_tenant()`; either layer alone
  SHALL return no rows of another tenant. — *Test*:
  `tests/security/test_tenant_isolation.py::test_rls_alone_blocks_other_tenant_chunks`,
  `tests/security/test_tenant_isolation.py::test_app_filter_alone_blocks_other_tenant_chunks`
- **FR-006**: WHEN generated SQL runs, THE SYSTEM SHALL only return rows of the user's own tenant, enforced by the
  `leave_records` policy; and the table catalog the SQL agent sees SHALL be the user's tenant's only, filtered in the
  app query AND by RLS. — *Test*: `tests/security/test_tenant_isolation.py::test_sql_rows_and_catalog_stay_in_tenant`
- **FR-007**: THE semantic cache key SHALL include the tenant, the user and the `acl_version`, so no entry is ever
  read across tenants. — *Test*: `tests/security/test_tenant_isolation.py::test_cache_key_carries_tenant`
- **FR-008**: WHEN chat history is read or written, THE row-level security policies SHALL also require the user's
  tenant, so a row of another tenant is never visible or writable. — *Test*:
  `tests/security/test_tenant_isolation.py::test_history_rls_checks_tenant`
- **FR-009**: THE database SHALL refuse a group membership whose user and group belong to different tenants. —
  *Test*: `tests/security/test_tenant_isolation.py::test_cross_tenant_membership_is_refused`
- **FR-010**: WHEN an email signs in with a password, THE SYSTEM SHALL look the user up within the requested tenant
  (default `cubegle`), so the same email in two tenants is two users. — *Test*: smoke (FR-001 test)
- **FR-011**: WHEN `sync --tenant <slug>` runs, THE SYSTEM SHALL read that tenant's folder and add, change or remove
  only that tenant's documents, tables and catalog entries, enforced by the ingest role's RLS policies; IF the slug is
  unknown, THEN the sync SHALL stop before writing. — *Test*:
  `tests/security/test_tenant_isolation.py::test_ingest_role_cannot_write_other_tenant`
- **FR-012**: IF an Acme user asks about content that exists only in Cubegle, THEN THE SYSTEM SHALL reply exactly as
  when no document matches at all. — *Test*: `tests/security/test_tenant_isolation.py::test_no_access_equals_no_data`
- **FR-013**: THE synthetic data generator SHALL write tenant `cubegle` (today's data, unchanged) and tenant `acme`
  (its own synthetic users, groups, documents with canaries and leave rows). — *Test*: manual
  (`docs/MANUAL_TESTING.md`)

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 1 | Identity from the JWT `sub` only; groups (and now tenant) from the DB | FR-003, FR-004 | `test_tenant_isolation.py::test_tenant_comes_from_db_row_not_request`, `::test_suspended_tenant_gets_plain_401` |
| 2 | Cache key includes `acl_version` | FR-007 (tenant added) | `test_tenant_isolation.py::test_cache_key_carries_tenant` |
| 3 | App filter AND RLS on chunks | FR-005, FR-008 | `test_tenant_isolation.py::test_rls_alone_blocks_other_tenant_chunks`, `::test_app_filter_alone_blocks_other_tenant_chunks`, `::test_history_rls_checks_tenant` |
| 4 | Generated SQL as `rag_reader` with RLS | FR-006 | `test_tenant_isolation.py::test_sql_rows_and_catalog_stay_in_tenant` |
| 6 | "No access" looks like "no data" | FR-012 | `test_tenant_isolation.py::test_no_access_equals_no_data` |

Invariant 5 is unchanged: retrieved text is still quoted data.

### Data Policy

- Data stored: a tenant row per company (name, slug, widget settings, allowed websites). No new personal data.
- Acme is fully synthetic (users, documents, leave rows), so the free-tier models still only see synthetic data
  (`DATA_MODE=synthetic`).
- LLM calls made: none new.

### Key Entities

- **Tenant**: one customer company: slug, name, sign-in issuer, widget key, allowed websites, widget look, status.
- Every existing entity (user, group, document, chunk, leave record, catalog entry, audit record, conversation,
  message) now belongs to exactly one tenant.

## Success Criteria *(mandatory)*

- **SC-001**: 0 rows of one tenant reachable by a user of another tenant, through the API or directly as the app's
  database roles, in the security tests.
- **SC-002**: Every Cubegle smoke question gives the same outcome after the upgrade as before it.
- **SC-003**: A second company can be added and given its own documents without touching the first company's data.

## Assumptions

- Tenants are created by the operator (migration seed or SQL) in this spec; self-service sign-up is out of scope.
- Cubegle keeps its current folder (`data/raw`); new tenants use `data/tenants/<slug>/raw`.
- User ids are globally unique, so a user-scoped query is already tenant-scoped; the tenant check is added on top.
