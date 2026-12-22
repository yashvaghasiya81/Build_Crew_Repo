# Implementation Plan: API gateway (one entry point in front of the widget and the API)

**Branch**: `009-api-gateway` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

<!--
  BUILD_CREW 3-FILE RULE: this folder holds only spec.md, plan.md and tasks.md.
  research.md -> ## Decisions, data-model.md -> ## Data model, contracts/ -> ## Interfaces,
  quickstart.md -> ## How to verify. tests/unit/test_spec_structure.py enforces it.
-->

## Summary

Add one Nginx container (`gateway`, port 80) in front of the stack. `/` goes to the widget, `/api/…` to
the API with the prefix removed, `/telegram/webhook` to the webhook service. Nginx adds a per-IP rate
limit, a 1 MB body cap, a 120 s read timeout, security headers and `server_tokens off`. The API keeps
every check it has today (JWT, per-user limit, CORS, ACL); `src/rag/` does not change. The widget's API
URL becomes the relative `/api`, so it works at any host address with no CORS. Phase 1 is additive (old
ports still open); Phase 2 binds the API, widget and webhook ports to `127.0.0.1` (the API publishes no port) after Phase 1 passes.

```
Browser ──► http://192.168.1.10 (gateway :80)
              ├─ /                 → web:5173
              ├─ /api/...          → api:8000 (/api/chat → /chat)
              └─ /telegram/webhook → telegram-webhook:8080
Telegram bot (polling) ──► http://api:8000 inside Docker (unchanged)
```

## Technical Context

**Modules touched**: none under `src/rag/`.
- New: `nginx/nginx.conf`, `tests/security/test_gateway.py`.
- Traffic dashboard (FR-012): `goaccess` service (`allinurl/goaccess`) reading the gateway's
  `gateway_logs` volume read-only and writing a real-time HTML report to `goaccess_report`; the
  gateway serves that report on a second server block (`listen 8081`, published
  `127.0.0.1:7880`), and GoAccess's WebSocket is published on `127.0.0.1:7890`. Free (MIT).
- Changed: `docker-compose.yml` (`gateway` service; uvicorn `--proxy-headers`; `VITE_API_URL`
  default `/api`; Phase 2 port bindings), `COMMANDS.md`, `docs/MANUAL_TESTING.md`, `SETUP.md`,
  `docs/product-brief.md` (roadmap row).

**New dependencies**: Docker image `nginx:alpine` (free). No Python or npm packages.

**Storage**: none.

**LLM tasks used**: none.

## Constitution Check

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | **1** The gateway sets only `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`; it adds no identity header and passes `Authorization` unchanged. The API still derives the user from the JWT `sub` (FR-009). Forwarded headers only change the logged client address, never identity or the per-user limit (keyed by `user.id`). **2–6** Not touched: the gateway never reads bodies, cache, chunks or SQL. |
| II. Light testing | One security test file `tests/security/test_gateway.py`: a static config smoke test (routes, limits, headers), the invariant-1 test, and the Phase 2 port test. Live checks are manual (How to verify). |
| III. Spec-anchored | Every FR names its test or manual check; `tasks.md` maps tasks to FRs. |
| IV. Module boundaries | No Python module changes. |
| V. Data policy | No LLM calls; the gateway logs method, path, status and address only. |

Re-checked after design: still passes.

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Gateway | Nginx (`nginx:alpine`), one config file | Free, one small container, standard for routing/limits/TLS later | Traefik/Kong (more moving parts); FastAPI-only (no single entry point for the widget) |
| Upstream addressing | `resolver 127.0.0.11` + variables (`set $api api:8000`) | Nginx starts even if `telegram-webhook` is down (FR-003) and re-resolves after a container restart gets a new IP | `upstream {}` blocks: fail at start if a host is missing and cache the IP. Use them later for load balancing |
| Prefix strip | `rewrite ^/api/(.*)$ /$1 break;` then `proxy_pass http://$api;` | With a variable in `proxy_pass` the URI is not replaced, so strip with `rewrite` (query string kept) | `proxy_pass http://api/;` (needs an `upstream` block) |
| Rate limit | `limit_req_zone $binary_remote_addr rate=10r/s`, `burst=60 nodelay` on `/api/` only, status 503 | Stops floods per IP but is far looser than the API's per-user 20/min, so normal use is never blocked | Limiting `/` too (static assets load in parallel) |
| Timeouts / size | `proxy_read_timeout 120s`, `client_max_body_size 1m` | Free models can take tens of seconds; questions are tiny | Defaults (60 s would cut slow answers) |
| Widget API URL | `VITE_API_URL: ${VITE_API_URL:-/api}` in compose | Same origin as the page, works on any IP, no CORS | Hard-coded host IP (breaks when the IP changes) |
| Real client IP | uvicorn `--proxy-headers --forwarded-allow-ips="*"` | API logs show the user's IP. Safe: only reachable through the gateway after Phase 2, and the address is never used for identity | Trusting only the gateway IP (Docker IPs change) |
| Vite host check | No change unless `/` returns 403 | Vite preview allows IPs and `localhost` by default; `Host` is passed through | `allowedHosts: true` now (turns off DNS-rebinding protection without need) |
| Phase 2 | Bind `5173`, `8080` to `127.0.0.1:`; publish no port for `api` | Other machines reach them only through the gateway. The host already runs a dev `uvicorn` on `127.0.0.1:8000`, which made `127.0.0.1:8000:8000` fail to bind; the host debugs the container API at `http://localhost/api` | Binding the API to `127.0.0.1:8000` (clashes with the host dev server) |
| Out of scope | Postgres/Redis/Phoenix/pgAdmin ports, HTTPS, webhook registration | Admin tools and teammates' local setups depend on them; HTTPS needs a domain | — |

## Data model

None: the gateway stores nothing. Nginx's rate-limit zone is a 10 MB in-memory table keyed by client
address, lost on restart.

## Interfaces

Public (gateway, port 80):

| Path | Goes to | Notes |
|---|---|---|
| `/` and everything not below | `web:5173` | widget |
| `/api/<path>` | `api:8000/<path>` | `/api/healthz`, `/api/auth/login`, `/api/auth/me`, `/api/auth/logout`, `/api/auth/link-code`, `/api/chat`; 503 past the per-IP burst; 413 over 1 MB |
| `/telegram/webhook` | `telegram-webhook:8080/telegram/webhook` | 502 when that service is down |

All responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, and no Nginx
version. `/auth/telegram/redeem` is reachable but still needs the bot secret (spec 006 FR-004).

Env: `VITE_API_URL` (default `/api`), `WIDGET_ORIGIN` (add `http://192.168.1.10`).

## How to verify

Prereqs: `.env` has `VITE_API_URL=/api` (or no `VITE_API_URL` line) and `WIDGET_ORIGIN` includes
`http://192.168.1.10`.

1. Static: `uv run pytest tests/security/test_gateway.py -q` passes.
2. Start: `docker compose up -d --build web gateway` and `docker compose up -d --no-deps api`.
   `docker compose ps` shows gateway, api, web, telegram up; `docker compose exec gateway nginx -t` → ok.
3. `curl http://localhost/api/healthz` → `{"status":"ok"}`; `curl -I http://localhost/` → 200 with
   `X-Frame-Options` and a `Server: nginx` header with no version.
4. Smoke through `http://localhost/api`: log in as alice, ask a document question, a data question,
   both, no answer, refused, a follow-up, a cache repeat; a bad token gets 401. Same outcomes as on `:8000`.
5. Browser at `http://192.168.1.10`: log in as alice, ask; DevTools shows `/api/chat`, no CORS errors.
6. 50 parallel `healthz` calls → some 503 from the gateway; 21 quick questions → the API's "Too many
   questions" text still appears.
7. A body over 1 MB → 413. `docker compose logs api` shows the client IP, not the gateway's.
8. Telegram: "Connect Telegram" in the widget → link → ask in the bot (polling, unchanged).
9. Phase 2: after `docker compose up -d` with the `127.0.0.1:` bindings, `curl http://192.168.1.10:8000/healthz`
   from another PC fails; steps 3–5 still pass.

Rollback: `docker compose stop gateway`, set `VITE_API_URL=http://192.168.1.10:8000`, `docker compose up -d --build web`.
