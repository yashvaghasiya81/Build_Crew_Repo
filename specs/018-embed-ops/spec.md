# Feature Specification: Embeddable widget and production operations

**Feature Branch**: `015-saas-ready`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "Part 1: widget.js served by the gateway; customer snippet
`<script src="https://<host>/widget.js" data-key="<widget_key>">`; GET /widget/config?key= returns title, colour and
realm URL, refused if the Origin is not allowed; demo page frontend/embed-demo/ on another port. Part 2: HTTPS with a
self-signed cert, 80 → 443, a commented certbot block and docs/DEPLOY.md; nightly pg_dump to ./backups keeping 7
days, scripts/restore.ps1, one restore tested on a temp DB; healthchecks on every service, /healthz/deep, Uptime Kuma
on 127.0.0.1:3001. Legal: draft terms, privacy policy, DPA and subprocessor list linked from the footers."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Embed the chatbot on the customer's website (Priority: P1)

A customer pastes one script tag on their website; a chat button appears in their colours; their employees sign in
with SSO and chat, seeing only what they're allowed to see.

**Independent Test**: the demo page on an allowed port shows the button, sign-in works, and a question gets a cited
answer; the same page on a port that is not allowed shows nothing and the API refuses it.

**Acceptance Scenarios**:

1. **Given** a website the tenant allowed, **When** it loads the snippet, **Then** the widget appears with the
   tenant's title and colour, and signs in with the tenant's SSO.
2. **Given** a website the tenant did not allow (or an unknown key), **When** it loads the snippet, **Then** the
   config call is refused, and the chat frame refuses to be shown inside it.

### User Story 2 - Run it safely in production (Priority: P1)

The operator gets HTTPS (with instructions for a real certificate), nightly database backups kept for 7 days with a
tested restore, and a monitoring page that shows every service's health.

**Acceptance Scenarios**:

1. **Given** the backup service runs, **When** a night passes, **Then** a new dump is in `./backups` and dumps older
   than 7 days are gone; **When** a dump is restored into an empty database, **Then** the data is all there.
2. **Given** any service is down, **When** the operator opens the monitoring page, **Then** it shows which one.

### User Story 3 - Legal basics (Priority: P2)

Draft terms of service, privacy policy, data-processing agreement and subprocessor list are linked from the website
and widget footers, clearly marked as drafts to be reviewed by a lawyer.

### Edge Cases

- A website is removed from the allowed list: within a minute its config call is refused and the frame stops loading.
- The widget's sign-in window is blocked: the widget says so.
- The deep health check never shows connection details or errors, only ok / failing per dependency.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: THE gateway SHALL serve `/widget.js`, which reads its `data-key`, asks `/api/widget/config`, and shows a
  chat button that opens the chat frame. — *Test*: manual (`docs/MANUAL_TESTING.md`)
- **FR-002**: WHEN `GET /widget/config?key=` is called, THE SYSTEM SHALL return the tenant's title, colour, tenant
  slug, sign-in URL and frame URL only if the key belongs to an active tenant AND the request's `Origin` is one of
  that tenant's allowed websites; otherwise it SHALL answer the same 403 for every failure. — *Test*:
  `tests/security/test_widget_security.py::test_config_refused_unless_origin_allowed`
- **FR-003**: THE chat frame `GET /widget/frame?key=` SHALL be sent with `Content-Security-Policy: frame-ancestors`
  listing exactly that tenant's allowed websites, so no other site can show it; an unknown key or inactive tenant
  SHALL get the FR-002 403. — *Test*: `tests/security/test_widget_security.py::test_frame_only_on_allowed_sites`
- **FR-004**: THE frame SHALL sign in with the tenant's SSO (spec 016) and keep the token in memory only, rendering
  answers as text. — *Test*: manual
- **FR-005**: THE system SHALL ship a demo page served on another port, allowed for Cubegle, and the same page on a
  second port that is not allowed. — *Test*: manual
- **FR-006**: THE gateway SHALL keep HTTPS on 443 and 80 → 443 (spec 016), with a commented Let's Encrypt block and
  `docs/DEPLOY.md` describing a real domain. — *Test*: manual
- **FR-007**: THE system SHALL dump the database every night into `./backups` and delete dumps older than 7 days;
  `scripts/restore.ps1` SHALL restore a dump into a named database. — *Test*: manual (restore drill)
- **FR-008**: EVERY compose service SHALL have a healthcheck; `GET /healthz/deep` SHALL report `ok` or `failing` for
  the database and Redis without any error detail; Uptime Kuma SHALL run on `127.0.0.1:3001`. — *Test*: smoke
  (`tests/integration/test_widget_smoke.py`)
- **FR-009**: THE website and widget footers SHALL link the four draft legal documents. — *Test*: manual
- **FR-010**: THE chat frame SHALL look and work like the CubexHR chat panel (spec 011): header with name, email,
  recent chats, new chat, log out and close; greeting with example questions; sources and copy on answers. It SHALL
  use the tenant's logo (or, without one, the first letter of its title) and the tenant's colour, shifted when needed
  so text stays readable. Questions asked there are saved to the user's own chat history (spec 014). — *Test*: manual
- **FR-011**: THE chat button SHALL be a round button in the tenant's colour; on screens up to 480 px wide the open
  chat SHALL fill the screen. The frame SHALL send its page only a "close" message, never the token, the email or any
  chat content. — *Test*: manual

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 6 | Failures look identical (unknown key = not allowed) | FR-002, FR-003 | `test_widget_security.py::test_config_refused_unless_origin_allowed`, `::test_frame_only_on_allowed_sites` |

Invariants 1–5 are unchanged: the frame signs in through spec 016 and calls the same `/chat`.

### Data Policy

- No new personal data. Backups contain the whole database and stay on the host (`./backups`, git-ignored).

## Success Criteria *(mandatory)*

- **SC-001**: A customer embeds the widget with one line and a first answer comes back in under a minute.
- **SC-002**: 0 responses to a website that is not allowed, in the tests and the live check.
- **SC-003**: A restore from last night's dump completes and matches row counts.

## Assumptions

- The widget key identifies a tenant's widget; it is not a secret (the Origin check and SSO protect access).
- Legal documents are templates, not legal advice.
