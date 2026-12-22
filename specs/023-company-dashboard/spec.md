# Feature Specification: Company dashboard

**Feature Branch**: `023-company-dashboard`

**Created**: 2026-12-22

**Status**: Implemented

**Input**: User description: "Company-wise dashboard after login: questions per day, how many people use it, answered / not
found / refused / failed, average answer time, document compared with leave-record questions, and performance metrics."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A company admin sees their own numbers (Priority: P1)

An admin signs in, opens Admin → Dashboard, picks a period and sees usage and speed for their company only.

**Independent Test**: sign in as the Acme admin and as the Cubegle admin: each sees different numbers, their own.

**Acceptance Scenarios**:

1. **Given** questions were asked in two companies, **When** an admin opens the dashboard, **Then** only their company's count.
2. **Given** a period without questions, **When** it is chosen, **Then** the page says so and times show a dash.

### Edge Cases

- A failed or refused question does no real work, so it is left out of the answer times.
- Past questions are included: the numbers come from the audit log that already exists.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: WHEN an admin opens the dashboard, THE SYSTEM SHALL show for the chosen period (1, 7, 30 or 90 days):
  questions, people who asked, answered, no answer, refused and failed; average, typical (median) and slow (95th
  percentile) answer time; answers from the cache; and answers from documents, own records or both; plus one row per
  day. — *Test*: manual / smoke
- **FR-002**: THE SYSTEM SHALL count only the signed-in admin's own company, taken from the database for the token's
  `sub`, never from the request. — *Test*: `tests/security/test_admin_security.py::test_dashboard_counts_only_the_admins_own_company`
- **FR-003**: IF the user is not an admin, THEN THE SYSTEM SHALL refuse with 403. — *Test*:
  `tests/security/test_admin_security.py::test_dashboard_counts_only_the_admins_own_company`
- **FR-004**: THE SYSTEM SHALL return counts and times only: no person, question, answer or SQL. — *Test*:
  `tests/security/test_admin_security.py::test_dashboard_counts_only_the_admins_own_company`

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | Requirements | Test |
|---|---|---|---|
| 1 | Identity from the JWT `sub` only | FR-002, FR-003 | `test_dashboard_counts_only_the_admins_own_company` |
| 3 | Filter in the query AND by RLS | FR-002: `tenant_id` in the query, the `audit_log_admin` policy, and the company's own database | `test_dashboard_counts_only_the_admins_own_company` |

### Data Policy

No AI model is called.

## Success Criteria *(mandatory)*

- **SC-001**: The dashboard opens within 2 seconds for 30 days of questions.
