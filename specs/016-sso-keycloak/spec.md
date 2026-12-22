# Feature Specification: Single sign-on with Keycloak

**Feature Branch**: `015-saas-ready`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "SSO login with Keycloak, one realm per tenant, OIDC Authorization Code + PKCE in the website
and widget, ID token exchanged at /auth/oidc/exchange for the existing app token. Keycloak group/role claims ignored.
Password login kept behind AUTH_PASSWORD_LOGIN. Wrong issuer, bad signature, expired token, unknown subject → same 401;
forged groups give nothing; an Acme token cannot become a Cubegle user. HTTPS on the gateway (self-signed) in this phase."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Sign in with the company account (Priority: P1)

A user opens the website, enters their company (e.g. `cubegle`) and clicks "Sign in with SSO". A sign-in window of
the company's identity provider opens; after signing in there, the window closes and the user is in the chat, with the
same access as before.

**Why this priority**: a customer company will not hand out separate passwords for the chatbot.

**Independent Test**: Alice signs in through the identity provider and asks "What is our leave policy?"; she gets the
same answer as with password sign-in.

**Acceptance Scenarios**:

1. **Given** Alice exists in Cubegle's identity provider and in the app, **When** she signs in with SSO, **Then** she
   gets an app session whose access equals her password session.
2. **Given** an Acme user, **When** they sign in with SSO for company `acme`, **Then** they get an Acme session.
3. **Given** a person who exists in the identity provider but not in the app, **When** they sign in, **Then** they
   are refused like any failed sign-in.

### User Story 2 - A forged or foreign sign-in gets nothing (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a sign-in token from another issuer, with a bad signature, for another audience, expired, with a wrong
   nonce or for an unknown person, **When** it is exchanged, **Then** the reply is the same refusal every time.
2. **Given** a valid token carrying extra group or role claims, **When** it is exchanged, **Then** the user's groups
   are exactly those in the app database.
3. **Given** a valid Acme token for an email that also exists in Cubegle, **When** it is exchanged for Cubegle,
   **Then** it is refused, and exchanged for Acme it gives only the Acme user.

### User Story 3 - Secure connection (Priority: P1)

**Acceptance Scenarios**:

1. **Given** the gateway, **When** a browser opens the plain-http address, **Then** it is redirected to the secure
   address, where the website, the API, the sign-in pages and the sign-in provider are all served.

### Edge Cases

- Password sign-in can be switched off; then the password form is hidden and the password route refuses.
- The Telegram link and the CubexHR host sign-in keep working unchanged.
- The sign-in window is blocked by the browser: the page says so and offers to retry.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: THE SYSTEM SHALL run a free identity provider (Keycloak) with its own database, served through the
  gateway under `/kc/`, with one realm per tenant (`cubegle`, `acme`) holding synthetic demo users. — *Test*: manual
  (`docs/MANUAL_TESTING.md`)
- **FR-002**: WHEN a user chooses SSO, THE website and the widget SHALL sign in with OIDC Authorization Code + PKCE
  (S256) in a sign-in window on the gateway's own origin and receive only the app token back. — *Test*: manual
- **FR-003**: WHEN `POST /auth/oidc/exchange {id_token, tenant, nonce}` is called, THE SYSTEM SHALL verify the
  token's signature against the tenant issuer's published keys (RS256 only), `iss` equal to the tenant's issuer, `aud`
  containing the client id, `exp`/`iat`, and `nonce`, and SHALL issue the existing app token. — *Test*:
  `tests/security/test_oidc_security.py::test_valid_token_gets_app_token`
- **FR-004**: IF the token's issuer, signature, audience, expiry or nonce is wrong, or the tenant is unknown or not
  active, THEN THE SYSTEM SHALL answer the same 401 body. — *Test*:
  `tests/security/test_oidc_security.py::test_bad_tokens_get_identical_401`
- **FR-005**: WHEN a valid token is exchanged, THE SYSTEM SHALL find the user by (tenant, `sub`); IF none is linked,
  THEN it SHALL link the tenant's user with the same email only when `email_verified` is true and that user has no
  link yet; otherwise it SHALL answer the FR-004 401. — *Test*:
  `tests/security/test_oidc_security.py::test_unknown_subject_and_unverified_email_refused`
- **FR-006**: THE SYSTEM SHALL ignore every group, role or tenant claim in the identity token; groups and tenant come
  from the app database only. — *Test*: `tests/security/test_oidc_security.py::test_forged_group_claims_give_nothing`
- **FR-007**: IF a token issued by one tenant's issuer is exchanged for another tenant, THEN THE SYSTEM SHALL refuse it
  with the FR-004 401, and a token never resolves to a user of another tenant. — *Test*:
  `tests/security/test_oidc_security.py::test_acme_token_cannot_become_cubegle_user`
- **FR-008**: WHILE `AUTH_PASSWORD_LOGIN` is false, THE SYSTEM SHALL refuse `POST /auth/login` and `GET /auth/config`
  SHALL report `password_login: false`; the default stays true for development, tests and evals. — *Test*: smoke
  (`tests/integration/test_oidc_smoke.py`)
- **FR-009**: THE SYSTEM SHALL offer `GET /auth/sso/config?tenant=<slug>` with the public sign-in endpoints and client
  id of that tenant, and 404 for an unknown tenant. — *Test*: smoke (FR-008 test)
- **FR-010**: THE gateway SHALL serve everything over HTTPS on 443 (self-signed certificate for now) and redirect plain
  http on 80 to it. — *Test*: manual
- **FR-011**: THE Telegram link flow and the CubexHR host sign-in SHALL work unchanged. — *Test*: manual

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 1 | Identity from our JWT `sub`; groups (and tenant) from the DB, never claims | FR-003 – FR-007 | `test_oidc_security.py::test_valid_token_gets_app_token`, `::test_bad_tokens_get_identical_401`, `::test_unknown_subject_and_unverified_email_refused`, `::test_forged_group_claims_give_nothing`, `::test_acme_token_cannot_become_cubegle_user` |
| 6 | Failures look identical | FR-004 | `test_oidc_security.py::test_bad_tokens_get_identical_401` |

Invariants 2–5 are unchanged: every route after sign-in uses the same app token and user as before.

### Data Policy

- Data stored: `users.oidc_subject` (the identity provider's id for the user). The identity token is verified and
  discarded, never stored or logged.
- The identity provider holds only synthetic demo users in this phase. No LLM calls are added.

### Key Entities

- **Identity link**: (tenant, subject) → one app user.

## Success Criteria *(mandatory)*

- **SC-001**: A user signs in with SSO and asks a first question in under 30 seconds.
- **SC-002**: 0 forged, foreign or expired tokens accepted in the security tests; every refusal is byte-identical.
- **SC-003**: Every existing smoke question gives the same outcome after this phase.

## Assumptions

- The bundled Keycloak is the identity provider for the demo; a customer's own OIDC provider can be set per tenant
  later through `tenants.oidc_issuer`.
- The app token lifetime (15 minutes) is unchanged; the user signs in again when it ends.
- The self-signed certificate is replaced with a real one when a domain exists (spec 018).
