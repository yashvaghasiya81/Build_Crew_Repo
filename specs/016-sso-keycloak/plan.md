# Implementation Plan: Single sign-on with Keycloak

**Branch**: `015-saas-ready` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

Add a Keycloak service (realms `cubegle`, `acme`) behind the gateway at `/kc/`, put the gateway on HTTPS, add a small
static sign-in page (`/sso/`) that runs OIDC Authorization Code + PKCE in a popup, and an API route that verifies the
resulting ID token and trades it for the existing app JWT. Nothing after sign-in changes.

## Technical Context

**Modules touched**: `src/rag/access/oidc.py` (new `OidcVerifier`), `access/{base,sql_store,memory_store,service}.py`,
`api/main.py` (`/auth/oidc/exchange`, `/auth/sso/config`, `/auth/config`, password flag), `shared/settings.py`,
migration `0010_oidc.py`, `keycloak/realms/*.json`, `frontend/sso/` (new static page), `frontend/website/src/`
(Login, api), `nginx/nginx.conf`, `docker-compose.yml`, `scripts/make_dev_cert.{ps1,sh}`.

**New dependencies**: None in Python (`pyjwt` + `cryptography` already installed; `PyJWKClient` fetches keys). No npm
package: PKCE is ~60 lines of Web Crypto in the static page.

**Storage**: `users.oidc_subject` (new), `users.password_hash` nullable. `rag_app` gets `UPDATE (oidc_subject)` on
users. Keycloak uses its own database `keycloak` and role `keycloak` in the same Postgres.

**LLM tasks used**: None.

## Constitution Check

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | Inv 1: the ID token only proves who signed in at the tenant's issuer; the app then issues its own JWT whose `sub` is our user id; groups and tenant still come from the DB per request; claims other than `iss/aud/exp/iat/sub/nonce/email/email_verified` are never read. Inv 6: every exchange failure raises `AuthError` → one fixed 401. |
| II. Light testing | `tests/security/test_oidc_security.py` (one test per requirement in the table) + smoke `tests/integration/test_oidc_smoke.py`. |
| III. Spec-anchored | Each FR maps to a task. |
| IV. Module boundaries | `OidcVerifier` lives in `access/` and is exported from `access/__init__.py`; `api/` only calls `AccessService.oidc_login`. |
| V. Data policy | Realms hold synthetic users only; `DATA_MODE=synthetic` unchanged. |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Where the browser runs OIDC | A static page `/sso/login.html` on the gateway origin, opened as a popup; it posts only the app token back to the opener with `postMessage(…, openerOrigin)` | One code path for the website and a widget on a customer site (the redirect always returns to our origin; no customer-origin redirect URIs or Keycloak CORS per customer); the host page is never navigated away | Redirect inside the website (breaks the embedded widget); `oidc-client-ts` npm package (dependency for ~60 lines) |
| Which token the API checks | The ID token (aud = client id), plus the nonce the page generated | Purpose-made for "who signed in" with an audience bound to our client | Access token (audience is the account service in Keycloak defaults) |
| Issuer per tenant | `tenants.oidc_issuer` if set, else `<KEYCLOAK_PUBLIC_URL>/realms/<slug>` | Bundled Keycloak works with no per-environment DB edits; a customer's own IdP can be configured later | Writing env-specific URLs into a migration |
| Fetching keys | Bundled realm: `<KEYCLOAK_INTERNAL_URL>/realms/<slug>/protocol/openid-connect/certs` over the Docker network; other issuers: their discovery document. Cached by `PyJWKClient` | The API never needs to reach the public HTTPS name (self-signed cert) | Fetching keys via the public URL |
| Linking users | By (tenant, `sub`); on first sign-in, the tenant's user with the same email if `email_verified` and not yet linked | Existing users keep their ids, history and ACLs | Keycloak user id = our user id (forces re-creating users); auto-creating users (admins add users, spec 017) |
| Password login | Kept, `AUTH_PASSWORD_LOGIN` default `true` | Tests, evals, the smoke script, Telegram linking and the real Gmail demo accounts keep working; production sets it false | Removing it |
| HTTPS timing | Moved into this phase from spec 018 | Web Crypto (PKCE) needs a secure origin off localhost, and Keycloak refuses http off localhost | Waiting for spec 018 |
| Certificate | Self-signed, SANs `localhost`, `127.0.0.1`, the LAN IP; files in `nginx/certs/` (git-ignored), made by `scripts/make_dev_cert.ps1` / `.sh` with the `alpine/openssl` image | Free, works offline; Let's Encrypt needs a domain (spec 018 docs) | mkcert (another install) |
| Keycloak mode | `start-dev --import-realm` with Postgres, `KC_HTTP_RELATIVE_PATH=/kc`, `KC_HOSTNAME=<PUBLIC_URL>/kc`, proxy headers `xforwarded`, dynamic backchannel | Realms are imported on first start; the issuer is stable whatever host the browser used | `start` (needs its own TLS/optimized build; for production, spec 018 docs) |

## Data model

- `users.oidc_subject text NULL`, `UNIQUE (tenant_id, oidc_subject)`.
- `users.password_hash` becomes nullable (an SSO-only user has none; password login refuses such a user).
- Grant: `UPDATE (oidc_subject) ON users TO rag_app` (first-sign-in link only; the store writes it only where it is
  still NULL).
- Keycloak realm (per tenant, `keycloak/realms/<slug>.json`): client `build-crew` (public, standard flow only, PKCE
  S256 required, redirect URIs `https://<host>/sso/login.html`), users with verified emails matching the app's
  synthetic users, password `changeme`.
- Downgrade 0010: drops the column and index; sets unusable `'!'` hashes where NULL, then NOT NULL again.

## Interfaces

- `POST /auth/oidc/exchange {id_token: str, tenant: str, nonce: str}` → `200 {access_token, token_type, expires_in,
  email}` or the fixed 401.
- `GET /auth/sso/config?tenant=<slug>` → `{tenant, issuer, authorization_endpoint, token_endpoint, client_id}` or 404.
- `GET /auth/config` → `{password_login: bool, sso: bool}`.
- `POST /auth/login` → 403 `{"detail": "Password sign-in is turned off."}` while `AUTH_PASSWORD_LOGIN=false`.
- `access.OidcVerifier(client_id, public_base, internal_base, key_resolver=None, leeway=30)`;
  `.issuer_for(slug, configured)`; `.verify(id_token, issuer, nonce) -> OidcIdentity(subject, email, email_verified)`.
- `AccessService.oidc_login(id_token, tenant_slug, nonce) -> IssuedToken`.
- Store additions: `get_tenant(slug) -> TenantInfo | None`, `get_user_by_subject(tenant_id, sub)`,
  `link_subject(user_id, sub) -> bool`.
- Popup contract: opener opens `/sso/login.html?tenant=<slug>&origin=<opener origin>`; on success the page posts
  `{type: "build-crew-sso", access_token, email}` to that origin and closes; `{type: "build-crew-sso-error"}` on failure.

## How to verify

1. `scripts/make_dev_cert.ps1` (or `.sh`) → `nginx/certs/dev.crt|dev.key`; `uv run --env-file .env alembic upgrade head`.
2. `docker compose up -d keycloak-db-init keycloak gateway api web` → `https://192.168.1.11/kc/realms/cubegle` answers.
3. `uv run pytest tests/security/test_oidc_security.py tests/integration/test_oidc_smoke.py -q` (CI database).
4. Browser: `https://192.168.1.11/` → company `cubegle` → Sign in with SSO → alice@example.com / changeme → ask
   "What is our leave policy?" → 20 days. Same for erin@acme.example with company `acme` → 18 days.
5. `uv run --env-file .env python scripts/gw_smoke.py --base https://localhost/api --insecure` → all ok.

## Source layout

```
src/rag/access/oidc.py                                   new
src/rag/shared/db/migrations/versions/0010_oidc.py       new
keycloak/realms/{cubegle,acme}.json                      new
frontend/sso/{login.html,sso.js}                         new
scripts/make_dev_cert.{ps1,sh}                           new
frontend/website/src/{api.ts,Login.tsx}                  edited
nginx/nginx.conf  docker-compose.yml                     edited
tests/security/test_oidc_security.py  tests/integration/test_oidc_smoke.py   new
```

## Complexity Tracking

None.
