# Implementation Plan: Telegram channel (link-code login, direct-message Q&A)

**Branch**: `006-telegram-integration` | **Date**: 2026-12-18 | **Spec**: [spec.md](./spec.md)

<!--
  BUILD_CREW 3-FILE RULE: this folder holds only spec.md, plan.md and tasks.md.
  research.md -> ## Decisions, data-model.md -> ## Data model, contracts/ -> ## Interfaces,
  quickstart.md -> ## How to verify. tests/unit/test_spec_structure.py enforces it.
-->

## Summary

A Telegram bot in direct messages gives the same answers as the web widget. A logged-in user asks
the web API for a one-time link code (`POST /auth/link-code`), then sends `/link <code>` to the bot.
The bot redeems the code once over an endpoint that only the bot can call
(`POST /auth/telegram/redeem`, `X-Bot-Secret`). It gets a normal JWT for that user and stores it
against the Telegram chat id, with a TTL equal to the token's life. The chat id is only a lookup key
for the stored token; identity still comes from the token's `sub`. Each question is forwarded to
the existing `POST /chat` over HTTP with that token, so every guardrail, ACL and audit step runs
unchanged. The bot shows the `answer` text that `/chat` returns, for every outcome, so no access and
no data look the same. Dev runs long polling; prod runs a webhook in a separate small ASGI app, because
`api/` may import only `assistant`, `access` and `shared`.

## Technical Context

**Modules touched**:
- New: `src/rag/telegram/` (channel adapter: `base.py`, `service.py`, `telegram_api.py`,
  `redis_links.py`, `api_client.py`, `messages.py`, `webhook.py`, `__main__.py`, `__init__.py`).
- New: `src/rag/access/link_codes.py` (code generation, HMAC hashing), `src/rag/access/redis_link_codes.py`.
- Changed: `src/rag/access/base.py` (`LinkCodeStore` Protocol), `src/rag/access/service.py`
  (`create_link_code`, `redeem_link_code`), `src/rag/access/__init__.py` (exports),
  `src/rag/api/main.py` (two routes; `telegram_bot_secret` parameter to `create_app`),
  `src/rag/shared/settings.py` (Telegram settings), `src/rag/shared/data_policy.py`
  (`enforce_channel_policy`), `docker-compose.yml` (`telegram` service).

**New dependencies**: None. `httpx` and `redis` are already declared in `pyproject.toml`.

**Storage**: No Postgres change and no new role. Redis only:
- link codes (`access`): `telegram:link_code:{hmac}`, TTL 300 s.
- linked chats (`telegram`): `telegram:link:{chat_id}` (token, session id), TTL = token lifetime.
Audit records for bot questions are written by `/chat` as the linked user, as today.

**LLM tasks used**: None directly. Questions reach `intent`, `sql` and `answer` through `/chat`,
which is unchanged.

## Constitution Check

*GATE: passes before design and again after it (re-checked at the end of this section).*

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | **1** Identity: the bot keeps only a JWT; `/chat` derives the user from its `sub` via the existing `current_user` (groups from DB each request). The Telegram chat id is never identity: it selects a stored token and nothing else. Redeem takes the user from the code store, never from the request body (FR-006). **6** The bot prints the `answer` text `/chat` returns for every outcome (FR-015). **2, 3, 4, 5** Not touched: no cache, chunk or SQL code is added, and `/chat` keeps them. |
| II. Light testing | One security test per invariant touched, in `tests/security/test_telegram_security.py` (named by FR in `spec.md`), plus one smoke test (link, ask, cited answer). |
| III. Spec-anchored | Every FR in the spec names its test or manual check. `tasks.md` maps tasks to FRs. |
| IV. Module boundaries | `rag.telegram` imports only `rag.shared`; it reaches the API over HTTP and never imports `assistant/` or `api/`. Link-code logic sits in `rag.access`, which `api/` already imports. `test_module_boundaries.py` covers both. |
| V. Data policy | Synthetic only. `enforce_channel_policy` refuses to start the bot when `DATA_MODE=real` (FR-013), whatever the models are labelled. Models are untouched. |

## Decisions

<!-- Replaces research.md. One row per real choice; skip the obvious. -->

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Where the bot lives | `src/rag/telegram/` as a channel adapter that calls `POST /chat` over HTTP | Keeps every security step in one place, and passes the module-boundary rules | Importing `assistant/` (boundary test fails, duplicates the flow); a route in `api/` (api may not import the telegram module) |
| Telegram library | Plain Bot API over `httpx` | Two endpoints are needed (`getUpdates`, `sendMessage`); `httpx` is already declared; keeps the sync design | `python-telegram-bot` (large async framework; the code base is sync) |
| Link-code storage | Redis, key = HMAC-SHA256 of the code keyed with `jwt_secret`, value = user id, TTL 300 s | Expiry is automatic. The keyed hash means a leaked Redis cannot be brute-forced offline without the app secret | Postgres table (needs a migration, no benefit); unkeyed SHA-256 (a 40-bit code space is weak once the hash leaks); storing the plain code |
| Single use | Atomic `GETDEL` on the code key | One round trip, so two concurrent redeems cannot both succeed | GET then DELETE (race window); a `used` flag (more state, same race) |
| Code format | 8 characters from a 32-symbol set with no `0 O 1 I`, drawn with `secrets.choice` | About 40 bits, and easy to type on a phone | 6 digits (too guessable); 16 characters (hard to type) |
| Redeem authentication | Header `X-Bot-Secret` compared with `hmac.compare_digest`; the route exists only when `telegram_bot_secret` is set (otherwise 404) | Simple, and only the bot holds it. Any mismatch returns the same 401 as a bad code | Per-user API keys (heavy); mTLS (infrastructure we do not have) |
| Redeem body | `{code}` only; no chat id | The server does not need the chat id: the bot stores the token itself. Sending it would look like identity | Sending the chat id so the server can bind the code to it (a binding the server cannot verify) |
| Stored bot token | Redis hash `telegram:link:{chat_id}` = `{token, session_id}`, TTL = `expires_in` from redeem | Survives a bot restart; expires with the token; chat id is only a key | In-process dict (lost on restart); Postgres (no need for durability) |
| Token lifetime | Same as the web token (`jwt_ttl_minutes`, default 15) | Revocation and expiry stay as strong as for the web. The cost: linked chats re-link when the token expires | A longer bot token (weakens revocation); a refresh endpoint (not in scope) |
| Webhook placement | Separate ASGI app `rag.telegram.webhook:app`, run by its own uvicorn; checks `X-Telegram-Bot-Api-Secret-Token` with `hmac.compare_digest` | `api/` may not import the telegram module, so the webhook needs its own process. Same `handle_update` as polling | A route in `api/main.py` (boundary violation); polling only in prod (works, but more load and more latency) |
| How the user links | The web widget's **Connect Telegram** button calls `POST /auth/link-code` and shows `https://t.me/<bot>?start=<code>`. Tapping it opens the bot, and Telegram sends `/start <code>`, which redeems the code. The user never types a code or a password (FR-018) | Works on phone and desktop with no copy-paste; the code is still single-use and 5 minutes | Typing `/link <code>` by hand (what the first version asked for) |
| Telegram username | `TELEGRAM_BOT_USERNAME` in `.env` (no `@`); without it the link is omitted and the button says Telegram is not set up | The link must name the bot; the API never guesses it | Hard-coding the name in code |
| Polling | `getUpdates` with `timeout=30`, offset tracking, backoff on Telegram errors | Works with no public URL in dev | Webhook only (needs HTTPS and a public URL on a laptop) |
| Reply text | The bot prints the `answer` from `/chat` for every outcome, and it never classifies outcomes itself | One source of fixed texts (`assistant/responses.py`), so no access and no data look the same (FR-015) | Bot-side fixed texts per outcome (duplicate strings that drift apart) |
| Bot-only messages | Fixed texts in `telegram/messages.py`: link-first, could-not-link, text-only, generic error | These do not depend on data, so the bot can own them | Sending these through `/chat` (would need a model call) |
| Output format | Plain text only: no `parse_mode`. Replies split at 4096 characters, preferring newline boundaries | Model and document text is shown literally (FR-007); answers never break Telegram's limit (FR-008) | MarkdownV2 (escaping bugs; text can carry markup) |
| `/chat` errors | 401 → delete the stored link and ask to re-link (FR-011); 422 → fixed "couldn't read that" text; 503 or timeout → generic error text. The `/chat` call timeout is 120 s | Each error maps to one fixed text; the timeout covers the intent (20 s) and answer (40 s) limits in `rag_config.yaml` plus a fallback. It was 30 s, which cut off answers that the API still produces | Retrying `/chat` on 503 (repeats model cost) |
| Session id | A UUID per linked chat, stored in the link record; `/new` replaces it | Matches the web widget's `session_id` and keeps conversation memory per user (003 FR-044) | Telegram message ids (change with every message) |
| Logging | Events carry `chat_hash` (first 16 hex of SHA-256 of the chat id), outcome codes and counts. Never question, answer or excerpt text | Ids and outcomes only (FR-014) | Raw chat ids in logs (they identify a person) |
| Data policy | `enforce_channel_policy(data_mode, "telegram")` in `shared/data_policy.py`, raising when `data_mode == "real"` | Telegram's servers see every reply, so the model-label check (`enforce_data_policy`) is not enough | Reusing `enforce_data_policy` (it checks model labels, not where replies go) |
| Revocation on web logout | Not handled: a linked chat keeps its token until it expires or the user sends `/logout` | Matches the open item in the spec; revoking by `sub` needs a store scan or an index | Revoke-by-user index now (extra state for a rare case) |

## Data model

- **Link code (Redis)**: key `telegram:link_code:{hmac}` → user id (string); TTL 300 s. Written by
  `POST /auth/link-code`, read and deleted by `GETDEL` in redeem. No other fields are stored.
- **Linked chat (Redis)**: key `telegram:link:{chat_id}` → hash `{token, session_id}`; TTL =
  token lifetime. Written after a successful redeem, rewritten by `/new`, deleted by `/logout`
  and on a `/chat` 401.
- **Postgres**: none. `audit_log` is unchanged.
- **State changes**: a code moves from issued → redeemed (deleted) or expired (TTL). A linked chat
  moves from linked → cleared (`/logout`, `/chat` 401, or TTL).

## Interfaces

- **HTTP, existing**: `POST /chat` (Bearer token; body `{question, session_id}`) → unchanged.
- **HTTP, new**: `POST /auth/link-code` (Bearer token; no body) → `201 {code, expires_in: 300}`;
  `401` with the existing generic body on any failure.
- **HTTP, new**: `POST /auth/telegram/redeem` (header `X-Bot-Secret`; body `{code}`) →
  `200 {access_token, token_type: "bearer", expires_in}`. Any failure, including a missing or wrong
  secret, a bad or reused code, or a deleted user → `401` with the same body as `/auth/login`.
  Route only registered when `telegram_bot_secret` is configured.
- **HTTP, new (webhook app)**: `POST /telegram/webhook`, header
  `X-Telegram-Bot-Api-Secret-Token` → `200` or `401`. Run as `rag.telegram.webhook:app`.
- **Protocols** (`src/rag/telegram/base.py`):
  - `TelegramApi`: `get_updates(offset, timeout) -> list[Update]`, `send_text(chat_id, text) -> None`.
  - `ApiClient`: `redeem(code) -> str | None` (returns `access_token`), `ask(token, question, session_id) -> ChatReply | Unauthorized`.
  - `LinkStore`: `get(chat_id) -> Link | None`, `save(chat_id, Link, ttl_seconds)`, `delete(chat_id)`.
  - `Link`: frozen dataclass `(token: str, session_id: UUID)`.
- **Protocol** (`src/rag/access/base.py`): `LinkCodeStore`: `put(key, user_id, ttl_seconds)`,
  `take(key) -> UUID | None` (atomic get-and-delete).
- **Service entry** (`src/rag/telegram/service.py`):
  `handle_update(update: Update, deps: BotDeps) -> None`, where `BotDeps` bundles the protocols
  above plus a logger. Commands: `/start`, `/link <code>`, `/new`, `/logout`, text question;
  group and channel chats ignored.
- **Access** (`src/rag/access/service.py`): `AccessService.create_link_code(user_id) -> str` and
  `AccessService.redeem_link_code(code) -> IssuedToken` (raises `AuthError`; checks the user still
  exists before issuing).
- **Public API** (`src/rag/telegram/__init__.py`): `handle_update`, `BotDeps`, `build_deps(settings)`.
- **Settings** (`shared/settings.py`): `telegram_bot_token`, `telegram_webhook_secret`,
  `telegram_bot_secret` (all `SecretStr | None`), `api_base_url` (default `http://localhost:8000`).
  All read from `.env`, never logged.
- **Files / formats**: none.

## How to verify

1. Add to `.env` (not committed): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_SECRET` (32+ characters),
   `API_BASE_URL`. Leave `DATA_MODE=synthetic`.
2. `docker compose up postgres redis api` and seed synthetic data (as in 003).
3. Log in: `POST /auth/login` → access token. Create a code: `POST /auth/link-code` with that
   token → an 8-character code.
4. Redeem as the bot: `POST /auth/telegram/redeem` with `X-Bot-Secret` and `{code}` → a token.
   Redeem the same code again → 401. Wrong secret → 401.
5. Start polling: `uv run python -m rag.telegram`. In a test bot chat send `/link <code>`, then
   "What is our leave policy?". Expect a cited plain-text answer.
6. Send `/logout`, then a question → "link first" reply, and no `/chat` call in the API log.
7. Refuse real data: `DATA_MODE=real uv run python -m rag.telegram` → exits with the policy error.
8. Webhook (prod shape): `uv run uvicorn rag.telegram.webhook:app --port 8090`, then
   `uv run python -m rag.telegram set-webhook --url https://<host>/telegram/webhook`. A request with
   a wrong `X-Telegram-Bot-Api-Secret-Token` → 401.
9. Tests, once at the end of the spec: `uv run pytest tests/security/test_telegram_security.py -q`
   while building; `uv run ruff check . && uv run mypy src && uv run pytest` and
   `uv run pytest tests/security` at the end.

## Source layout

```text
src/rag/telegram/
├── __init__.py       # public API: handle_update, BotDeps, build_deps
├── base.py           # TelegramApi, ApiClient, LinkStore, Link
├── service.py        # handle_update (commands, routing of text to /chat)
├── telegram_api.py   # Bot API over httpx (getUpdates, sendMessage, split_message)
├── api_client.py     # /chat and /auth/telegram/redeem over httpx
├── redis_links.py    # LinkStore on Redis
├── messages.py       # the bot's own fixed texts
├── webhook.py        # ASGI app for the webhook (its own process)
└── __main__.py       # polling loop; `set-webhook` command

src/rag/access/
├── link_codes.py         # new_code, hash_code (HMAC)
├── redis_link_codes.py   # LinkCodeStore on Redis (GETDEL)
└── (changed) base.py, service.py, __init__.py

tests/security/test_telegram_security.py
```

## Complexity Tracking

> Fill ONLY if the Constitution Check has a violation that must be justified.

None. The webhook is a second process only because `api/` may not import the telegram module,
which keeps the boundary rule intact.
