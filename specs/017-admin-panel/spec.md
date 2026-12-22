# Feature Specification: Admin panel per tenant

**Feature Branch**: `015-saas-ready`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "Admin panel per tenant. users.role (admin | member) loaded from the DB on each request.
A new rag_admin DB role, RLS-limited to the admin's own tenant. API /admin/* (403 for non-admins): users (list, add,
disable), groups and memberships (changes bump acl_version), documents (list, upload with users/groups → ingestion,
delete), widget settings (allowed websites, title, colour, widget key and embed snippet), usage (questions per day from
audit_log). Website /admin page with Users, Groups, Documents, Widget, Usage tabs. CORS per tenant: union of active
tenants' allowed_origins (cached 60 s) plus WIDGET_ORIGIN. Member gets 403 on every admin route; an Acme admin cannot
see or change Cubegle users, groups or documents."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Manage people and groups (Priority: P1)

A company admin opens the admin page, adds a colleague, puts them in the right groups and later disables a leaver. The
change takes effect on the person's next question, without a restart.

**Why this priority**: a customer cannot run the assistant if every user change needs the vendor.

**Independent Test**: Cubegle's admin adds bob to the HR group; bob's next question sees HR documents; removing him
hides them again.

**Acceptance Scenarios**:

1. **Given** an admin, **When** they add a user with an email, **Then** the user exists in the admin's company only, as
   a member, and can sign in with SSO (linked by verified email).
2. **Given** a user in a group, **When** the admin removes the membership, **Then** that user's next answer no longer
   uses documents shared only with that group (cached answers included).
3. **Given** an admin disables a user, **When** that user calls any route, **Then** they are refused like a signed-out
   user.

### User Story 2 - Members and other companies get nothing (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a member (not admin), **When** they call any admin route, **Then** the reply is 403 and nothing changes.
2. **Given** an Acme admin, **When** they list, change or delete users, groups, memberships or documents, **Then**
   only Acme's appear or change; naming a Cubegle id gives the same "not found" as an id that does not exist.
3. **Given** a token whose claims say "admin", **When** the database says member, **Then** the user is a member.

### User Story 3 - Manage documents (Priority: P2)

An admin uploads a policy file, chooses who may read it, and sees it in the list; they can delete it later.

**Acceptance Scenarios**:

1. **Given** an admin uploads a text, Markdown, PDF or Word file and chooses users and/or groups, **When** the upload
   finishes, **Then** the document is ingested for the admin's company with exactly those readers.
2. **Given** an uploaded document, **When** the admin deletes it, **Then** it and its passages are gone and no answer
   cites it.

### User Story 4 - Widget settings and usage (Priority: P2)

An admin sets the websites allowed to embed the chatbot, its title and colour, copies the embed snippet, and looks at
how many questions were asked per day.

**Acceptance Scenarios**:

1. **Given** an admin saves an allowed website, **When** that website calls the API from a browser, **Then** it is
   allowed within a minute; a website no tenant allowed is refused.
2. **Given** questions were asked, **When** the admin opens Usage, **Then** they see per-day counts for their company
   only, with no question text.

### Edge Cases

- An admin cannot disable themselves or remove the last admin (the company would be locked out).
- Bad input (invalid email, colour, website address, empty group name, file too large or of an unknown type) is
  refused with a clear message and changes nothing.
- Deleting a group removes its memberships and bumps the members' access version.
- The website shows the admin link and page only to admins; a member who opens `/admin` sees "not allowed".

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: THE SYSTEM SHALL store a role (`admin` or `member`, default `member`) per user and SHALL load it from
  the database on every request, never from token claims. — *Test*:
  `tests/security/test_admin_security.py::test_role_comes_from_db_not_claims`
- **FR-002**: IF a non-admin calls any `/admin/*` route, THEN THE SYSTEM SHALL answer 403 and change nothing. —
  *Test*: `tests/security/test_admin_security.py::test_member_gets_403_everywhere`
- **FR-003**: THE SYSTEM SHALL run every admin read and write as a dedicated database role whose row policies limit it
  to the admin's own tenant, AND filter by tenant in the app query; an id from another tenant SHALL give the same 404
  as an unknown id. — *Test*: `tests/security/test_admin_security.py::test_acme_admin_cannot_touch_cubegle`
- **FR-004**: WHEN an admin lists, adds or disables users, THE SYSTEM SHALL do so only within their tenant; a new user
  has no password and signs in with SSO. — *Test*: smoke (`tests/integration/test_admin_smoke.py`)
- **FR-005**: WHEN an admin creates or deletes a group or adds or removes a membership, THE SYSTEM SHALL bump the
  `acl_version` of every affected user in the same transaction, so the cache and access refresh on the next request. —
  *Test*: `tests/security/test_admin_security.py::test_membership_change_bumps_acl_version`
- **FR-006**: IF an admin would disable themselves or demote or disable the tenant's last active admin, THEN THE
  SYSTEM SHALL refuse it with 409. — *Test*: smoke
- **FR-007**: WHEN an admin uploads a document (≤ 10 MB; `.md`, `.txt`, `.pdf`, `.docx`, and since spec 022 `.png`, `.jpg`) with chosen users and/or
  groups of their tenant, THE SYSTEM SHALL ingest it for that tenant with exactly those readers; IF a chosen reader is
  not in the tenant, THEN it SHALL refuse the upload. — *Test*: smoke
- **FR-008**: WHEN an admin deletes an uploaded document, THE SYSTEM SHALL delete it and its chunks for that tenant
  only and bump its readers' `acl_version`; a document synced from another source SHALL be refused with 409 (it is
  managed at its source). —
  *Test*: `tests/security/test_admin_security.py::test_acme_admin_cannot_touch_cubegle`
- **FR-009**: THE SYSTEM SHALL let an admin read and change their tenant's allowed websites (https origins, or
  http:// for localhost and private network addresses (RFC 1918) for testing), widget title and colour, and SHALL
  show the widget key and embed snippet. — *Test*:
  `tests/security/test_widget_security.py::test_plain_http_websites_only_on_the_local_network`
- **FR-010**: THE SYSTEM SHALL show an admin per-day question counts (and answer outcome counts) for their tenant
  from the audit log for the last 30 days, without question or answer text. — *Test*: smoke
- **FR-011**: THE API SHALL allow cross-origin browser calls only from the union of active tenants' allowed websites
  (refreshed at least every 60 s) plus the configured development origins. — *Test*: smoke
- **FR-012**: THE website SHALL offer an admin page with Users, Groups, Documents, Widget and Usage tabs, linked only
  for admins. — *Test*: manual (`docs/MANUAL_TESTING.md`)

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 1 | Identity and groups (and role) from the DB, never claims | FR-001, FR-002 | `test_admin_security.py::test_role_comes_from_db_not_claims`, `::test_member_gets_403_everywhere` |
| 2 | Cache key includes `acl_version` | FR-005 | `test_admin_security.py::test_membership_change_bumps_acl_version` |
| 3 | Chunk filtering in the app AND the database | FR-003, FR-008 | `test_admin_security.py::test_acme_admin_cannot_touch_cubegle` |
| 6 | "No access" = "no data" | FR-003 | `test_admin_security.py::test_acme_admin_cannot_touch_cubegle` |

Invariants 4–5 are unchanged: admin routes run no generated SQL and no LLM.

### Data Policy

- Data stored: `users.role`, `users.disabled`, uploaded files under `data/tenants/<slug>/uploads/`. Usage reads only
  counts from the audit log, which holds no question text.
- Only synthetic data is uploaded in this phase. No LLM calls are added.

### Key Entities

- **Role**: admin or member, per user.
- **Allowed website**: an origin a tenant lets embed the widget.

## Success Criteria *(mandatory)*

- **SC-001**: An admin adds a user to a group and that user sees the group's documents on their next question, in
  under 2 minutes end to end.
- **SC-002**: 0 admin routes reachable by a member, and 0 cross-tenant reads or writes in the security tests.
- **SC-003**: A newly allowed website can call the API within 60 seconds.

## Assumptions

- The first admins are set by the seed script (alice for Cubegle, erin for Acme); admins then manage the rest.
- Uploads wait in a queue and are ingested by the ingestion worker (within about a minute when it runs), through the
  existing pipeline; the admin sees pending, ingested or failed.
- Roles are company-wide; there are no per-group admins.
