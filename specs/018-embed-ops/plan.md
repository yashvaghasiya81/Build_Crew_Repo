# Implementation Plan: Embeddable widget and production operations

**Branch**: `015-saas-ready` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

`/widget.js` (static, gateway) injects a button and an iframe. The iframe is an HTML page served BY THE API
(`/widget/frame`) so its `frame-ancestors` CSP can list the tenant's allowed websites exactly; it loads a small static
chat script from `/embed/` and signs in with the spec 016 popup. Ops: a `backup` service, healthchecks, `/healthz/deep`,
Uptime Kuma, certbot notes, draft legal pages.

## Technical Context

**Language/Version**: Python 3.12; vanilla JS (no build) for widget.js and the frame
**Primary Dependencies**: FastAPI, nginx, postgres image (pg_dump), louislam/uptime-kuma:1
**Storage**: unchanged schema (no migration)
**Testing**: light: `tests/security/test_widget_security.py`, `tests/integration/test_widget_smoke.py`
**Constraints**: no inline script in the frame (CSP `script-src 'self'`); the token never leaves the frame's memory

## Constitution Check

| Principle | Status |
|---|---|
| Spec-driven, EARS, 3 files | Pass |
| No-access = no-data | Pass: one 403 for unknown key, inactive tenant, missing or wrong Origin |
| Light testing | Pass |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Who may frame the chat | API serves the frame HTML with `frame-ancestors <tenant origins>` | Exact per-tenant list, changes with the admin setting | nginx static CSP (one list for all), `frame-ancestors https:` (any site) |
| Frame UI | The CubexHR React panel (`frontend/widget/src/frame.tsx` + `App.tsx`), built into `frontend/embed/frame.js` and `embed.css`; the built files are committed. `widget.js` stays hand-written | One design and one chat code for both; about 57 kB gzipped, loaded only when the chat is opened; no inline code, so the CSP is unchanged | The earlier vanilla frame (tiny, but looked different and had no history) |
| Company logo | The gateway serves the sign-in page's logo files at `/embed/logos/<slug>.svg` | One file per company for both places | Logo upload in the admin panel (later) |
| Origin check for config | Browser `Origin` header against `tenants.allowed_origins` | A browser can't forge it; CORS also applies | Referer (spoofable, often stripped) |
| Demo pages | Gateway serves `frontend/embed-demo/` on `127.0.0.1:8090` (allowed) and `127.0.0.1:8091` (not allowed) | Shows both outcomes from one folder | A separate container |
| Backups | `backup` service: postgres image, loop `pg_dump -Fc` at 02:00 UTC, `find -mtime +7 -delete` | No cron daemon needed | Host scheduled task (not portable) |
| Deep health | `/healthz/deep`: `SELECT 1` as rag_app, Redis `PING`; 503 if any fails; no details | Kuma and compose can use it | Exposing error strings |
| Legal pages | `docs/legal/*.md` served at `/legal/` as text by nginx | Single source, linked from footers | HTML copies |

## Data model

No schema change. `tenants.allowed_origins` (spec 015/017) drives both CORS and `frame-ancestors`. Dev seed adds
`http://localhost:8090` to Cubegle's allowed websites.

## Interfaces

| Route | Notes |
|---|---|
| `GET /widget/config?key=` | Needs `Origin` in the tenant's list → `{tenant, title, color, frame_url, sso_url}`; else 403 `{"detail":"Widget not available."}` |
| `GET /widget/frame?key=` | HTML; `Content-Security-Policy: default-src 'self'; script-src 'self'; connect-src 'self' https:; frame-ancestors <origins>`; else 403 |
| `GET /healthz/deep` | `{"database":"ok","redis":"ok"}` or 503 with `failing` values |
| Snippet | `<script src="https://<host>/widget.js" data-key="<widget_key>" async></script>` |

## How to verify

1. `uv run pytest tests/security/test_widget_security.py tests/integration/test_widget_smoke.py -q`.
2. `docker compose up -d gateway api backup uptime-kuma`; open `http://localhost:8090` (accept the dev cert at
   `https://localhost` first): button, SSO as alice, cited answer. `http://localhost:8091`: no button; console shows 403.
3. `docker compose exec backup /backup.sh` → a dump in `./backups`; `.\scripts\restore.ps1 -Dump <file> -Database
   restore_check` → counts match.
4. `curl -k https://localhost/api/healthz/deep`; `docker compose ps` shows healthy; Kuma on `http://127.0.0.1:3001`.

## Source layout

```text
src/rag/api/widget_routes.py, src/rag/api/main.py (healthz/deep)
src/rag/access/{base,sql_store,memory_store}.py   # tenant by widget key
frontend/embed/widget.js, frontend/embed-demo/index.html
frontend/embed/{frame.js,embed.css}   # built from frontend/widget/src: `npm run build:frame` in frontend/widget
frontend/widget/src/{frame.tsx,frame.css,SsoSignIn.tsx,brandColor.ts}, frontend/widget/vite.frame.config.ts
nginx/nginx.conf, docker-compose.yml, scripts/backup.sh, scripts/restore.ps1
docs/DEPLOY.md, docs/legal/*.md
tests/security/test_widget_security.py, tests/integration/test_widget_smoke.py
```

## Complexity Tracking

None.
