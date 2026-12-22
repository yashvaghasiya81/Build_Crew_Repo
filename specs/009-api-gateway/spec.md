# Feature Specification: API gateway (one entry point in front of the widget and the API)

**Feature Branch**: `009-api-gateway`

**Created**: 2026-12-20

**Status**: Implemented

**Input**: User description: "Nginx as the API gateway (single entry point): one address/port (:80) routing / to the web widget, /api/ to the API (prefix stripped), /telegram/webhook to the Telegram webhook; per-IP rate limit, timeouts, body size limits, security headers, hides backend ports. The API keeps JWT auth, per-user rate limit, CORS and access control. Phase 1 is additive (old ports stay open); Phase 2 binds the old ports to the host only, after every check passes. The API sees the real client IP. The widget calls the API with a relative URL."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Use the assistant from one address (Priority: P1)

Alice opens `http://192.168.1.10` (no port) on her PC or a teammate's PC, logs in and asks "What is our leave
policy?". She gets the same cited answer as before. The browser talks to one address only; there are no
cross-origin calls.

**Why this priority**: This is the feature: one entry point, nothing broken.

**Independent Test**: `uv run pytest tests/security/test_gateway.py -k smoke` (gateway config) and the live
checks in plan.md "How to verify".

**Acceptance Scenarios**:

1. **Given** the stack is running, **When** a browser opens `/`, **Then** the widget loads.
2. **Given** the widget is loaded, **When** Alice logs in and asks a question, **Then** the calls go to `/api/auth/login` and `/api/chat` on the same address and she gets a cited answer.
3. **Given** a bad or missing token, **When** `/api/chat` is called, **Then** the answer is 401, exactly as from the API directly.

---

### User Story 2 - The gateway adds protection without changing access control (Priority: P1)

The gateway limits request rate per client address, caps request size, sets timeouts long enough for slow
answers, adds basic security headers and hides its version. It never decides who a user is: the API still
checks the token, the per-user limit, CORS and every access rule.

**Why this priority**: The gateway is a new public entry point. It must not weaken the security invariants.

**Independent Test**: `uv run pytest tests/security/test_gateway.py`.

**Acceptance Scenarios**:

1. **Given** a burst of requests from one address beyond the allowed burst, **When** they hit `/api/`, **Then** the extra ones get 503 from the gateway and normal use (one question at a time) is never blocked.
2. **Given** a request body over 1 MB, **When** it is sent to `/api/`, **Then** the gateway rejects it with 413.
3. **Given** a request carrying a header that names a user (for example `X-User-Id`), **When** it passes the gateway, **Then** the API still takes identity only from the JWT `sub`.

---

### User Story 3 - Close the old ports (Priority: P2)

After every Phase 1 check passes, the API, widget and webhook ports are bound to the host only. Teammates can
reach the assistant only through the gateway; the host can still debug on the old ports.

**Why this priority**: Hardening; done only after Phase 1 is proven.

**Independent Test**: Live checks in plan.md "How to verify" (Phase 2).

**Acceptance Scenarios**:

1. **Given** Phase 2 is applied, **When** a teammate's PC calls `http://192.168.1.10:8000/healthz`, **Then** the connection fails, while `http://192.168.1.10/api/healthz` still answers.

---

### Edge Cases

- What happens when the webhook container is not running? The gateway still starts and serves `/` and `/api/`; `/telegram/webhook` returns 502.
- What happens when an answer takes 60 s on a free model? The gateway waits up to 120 s before giving up, so the answer arrives.
- What happens when the API is restarted? The gateway keeps running and recovers on the next request (it resolves service names at request time).
- What happens to the Telegram polling bot? Nothing: it calls the API inside Docker directly, not through the gateway.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: WHEN a request arrives at the gateway under `/api/`, THE SYSTEM SHALL forward it to the API with the `/api` prefix removed (`/api/chat` → `/chat`), and SHALL pass the `Authorization` header unchanged. — *Test*: `tests/security/test_gateway.py::test_gateway_routes_and_limits` (smoke)
- **FR-002**: WHEN a request arrives at the gateway for any other path, THE SYSTEM SHALL forward it to the web widget. — *Test*: smoke (FR-001 test)
- **FR-003**: WHERE the Telegram webhook service runs, THE SYSTEM SHALL forward `/telegram/webhook` to it; IF that service is down, THEN THE SYSTEM SHALL still start and serve all other routes. — *Test*: manual
- **FR-004**: IF one client address sends more than 10 requests per second to `/api/` beyond a burst of 60 (behind Docker Desktop every PC on the network arrives as one address, so 20 people share it), THEN THE SYSTEM SHALL reject the excess with 503; the API's per-user limit SHALL still apply. — *Test*: smoke (FR-001 test) + manual
- **FR-005**: IF a request body is larger than 1 MB, THEN THE SYSTEM SHALL reject it with 413. — *Test*: smoke (FR-001 test)
- **FR-006**: WHEN the gateway waits for the API, THE SYSTEM SHALL wait up to 120 s for a response. — *Test*: manual
- **FR-007**: THE SYSTEM SHALL hide the gateway version and SHALL add `X-Content-Type-Options: nosniff` and `X-Frame-Options: SAMEORIGIN` to responses. — *Test*: smoke (FR-001 test)
- **FR-008**: THE SYSTEM SHALL pass the client's address to the API in forwarding headers, and the API SHALL log that address, not the gateway's. — *Test*: manual
- **FR-009**: IF a request carries identity headers (any header other than `Authorization`), THEN THE SYSTEM SHALL still take the user only from the JWT `sub`; the gateway SHALL NOT add or trust any identity header. — *Test*: `tests/security/test_gateway.py::test_gateway_adds_no_identity_headers`
- **FR-010**: WHEN the widget calls the API, THE SYSTEM SHALL use the same origin as the page (`/api`), so the widget works on any host address without CORS. — *Test*: manual
- **FR-012**: WHERE the traffic dashboard runs, THE SYSTEM SHALL write a second gateway access log holding only client address, time, method, original path without query string, status, size and duration, and SHALL serve a GoAccess dashboard built from it on the host loopback only (page `127.0.0.1:7880`, live updates `127.0.0.1:7890`); the dashboard SHALL only read the log, never sit in the request path. — *Test*: `tests/security/test_gateway.py::test_backend_ports_are_host_only` (loopback ports) + manual
- **FR-013**: WHEN a request arrives at the gateway's second entrance (port 5174, the CubexHR host page of spec 012), THE SYSTEM SHALL forward `/api/` to the API exactly as FR-001 (prefix removed, same limits and timeouts) and everything else to the widget container, which SHALL publish no port of its own, so the embedded chatbot calls the API on its page's own origin. — *Test*: `tests/security/test_gateway.py::test_hrms_entrance_serves_api_on_the_same_origin_and_widget_has_no_port`
- **FR-011**: WHERE Phase 2 is applied, THE SYSTEM SHALL expose the widget and webhook ports on the host loopback only and SHALL publish no API port, so other machines reach them only through the gateway. — *Test*: `tests/security/test_gateway.py::test_backend_ports_are_host_only` + manual

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 1 | Identity from JWT `sub` only; groups from DB | IF a request carries an identity header, THEN THE SYSTEM SHALL ignore it; the gateway SHALL NOT add one (FR-009). | `test_gateway.py::test_gateway_adds_no_identity_headers` |

No other invariant changes: the gateway passes requests through and never reads answers, chunks, SQL or the
cache. Code under `src/rag/` is unchanged.

### Data Policy

- Data used by this feature: whatever already flows through the API; the gateway stores nothing and logs only
  method, path, status and client address (no bodies).
- LLM calls made: none.

### Key Entities

- **Gateway**: the one public entry point; routes paths to the widget, the API and the webhook.

## Success Criteria *(mandatory)*

- **SC-001**: A user on another PC on the network can log in and get a cited answer at the single address, with no port in the URL.
- **SC-002**: All 8 smoke questions (document, data, both, no answer, refused, follow-up, cache repeat, bad token) give the same outcome through the gateway as they did directly.
- **SC-003**: A slow answer (up to 120 s) completes through the gateway.
- **SC-004**: After Phase 2, the old ports are unreachable from another PC and every check in SC-001–SC-003 still passes.

## Assumptions

- The host's LAN address is `192.168.1.10` and port 80 is free.
- HTTPS (443, Let's Encrypt), a public domain, registering the webhook URL and several API replicas are later work, not this spec.
- Postgres, Redis, Phoenix and pgAdmin ports are out of scope (admin tools, unchanged).
- The user edits `.env` (`VITE_API_URL=/api` or unset, and adds `http://192.168.1.10` to `WIDGET_ORIGIN`); nothing else in `.env` changes.
