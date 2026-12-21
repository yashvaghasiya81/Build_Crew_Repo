# Tasks: API gateway (one entry point in front of the widget and the API)

**Input**: `specs/009-api-gateway/spec.md`, `specs/009-api-gateway/plan.md`

**Tests**: LIGHT MODE. One security test file (`tests/security/test_gateway.py`) covering invariant 1 and
the config smoke; everything else is a manual live check from plan.md "How to verify".

## Phase 1: Setup

- [X] T001 Create `nginx/nginx.conf`: Docker resolver + variables for `api`, `web`, `telegram-webhook`; `/api/` with prefix strip, `/telegram/webhook`, `/`; forwarding headers; 120 s read timeout; 1 MB body cap; per-IP limit 10 r/s burst 20 on `/api/`; `server_tokens off`; security headers (FR-001–FR-007, FR-009)

## Phase 2: Foundational

- [X] T002 Add `gateway` service (`nginx:alpine`, `80:80`, config mounted read-only, depends on api and web) to `docker-compose.yml`
- [X] T003 Add `--proxy-headers --forwarded-allow-ips="*"` to the api uvicorn command in `docker-compose.yml` (FR-008)

## Phase 3: User Story 1 - Use the assistant from one address (P1)

**Independent test**: `curl http://localhost/api/healthz`, smoke questions through `http://localhost/api`, browser at `http://192.168.1.10`.

- [X] T004 [US1] Set the web service `VITE_API_URL` default to `/api` in `docker-compose.yml` (FR-010)
- [X] T005 [US1] Rebuild/restart `web`, `gateway` and `api` only (no `down -v`); run `nginx -t` and the How-to-verify steps 2–5, 7–8; fix `web/vite.config.ts` only if `/` returns 403

## Phase 4: User Story 2 - Protection without changing access control (P1)

**Independent test**: `uv run pytest tests/security/test_gateway.py -q`.

- [X] T006 [US2] Write `tests/security/test_gateway.py`: config smoke (routes, prefix strip, limits, headers) and `test_gateway_adds_no_identity_headers` (only the four forwarding headers are set, `Authorization` is not touched, and the API ignores an `X-User-Id` header), tagged `@pytest.mark.spec("009", "FR-…")`
- [X] T007 [US2] Live check: burst of 50 `healthz` → some 503; body over 1 MB → 413 (How to verify step 6–7)

## Phase 5: User Story 3 - Close the old ports (P2)

**Independent test**: `curl http://192.168.1.10:8000/healthz` from another PC fails; gateway still works.

- [X] T008 [US3] Bind `5173`, `8080` to `127.0.0.1:` and drop the `api` port (host dev server owns 127.0.0.1:8000) in `docker-compose.yml`, add `test_backend_ports_are_host_only` to `tests/security/test_gateway.py` (FR-011)
- [X] T009 [US3] Recreate `api`, `web` (and `telegram-webhook` if running) and re-run How-to-verify steps 3–5

## Phase 6: Polish

- [X] T010 [P] Update `COMMANDS.md`, `docs/MANUAL_TESTING.md`, `SETUP.md` with the gateway URL `http://192.168.1.10` and the `.env` changes
- [X] T011 [P] Add the `009-api-gateway` row to the roadmap in `docs/product-brief.md`
- [X] T013 Add the GoAccess traffic dashboard (FR-012): second access log in `nginx/nginx.conf`, `goaccess` service and volumes in `docker-compose.yml`, host-only ports 7880/7890
- [X] T014 Second gateway entrance on :5174 for CubexHR with same-origin `/api` (FR-013); widget publishes no port
- [X] T012 Run `uv run ruff check . && uv run mypy src && uv run pytest` and `uv run pytest tests/security`; set spec Status to Implemented

## Dependencies

T001 → T002/T003 → US1 (T004–T005) → US2 (T006–T007) → US3 (T008–T009, only after US1 and US2 pass) → Polish.
T010 and T011 can run in parallel with US3.

## Implementation strategy

MVP = Phase 1–3 (gateway working, old ports still open). Phase 5 only after every Phase 1 check passes.
