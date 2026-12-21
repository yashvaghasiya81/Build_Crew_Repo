# Tasks: Telegram channel (link-code login, direct-message Q&A)

**Input**: `specs/006-telegram-integration/spec.md`, `specs/006-telegram-integration/plan.md`

**Tests (light mode)**: exactly one security file, `tests/security/test_telegram_security.py`, written
before the code it covers (T014, T019). It holds the security tests and the one smoke test
(`test_link_then_ask_returns_cited_answer`). No other test tasks. While building, run only that
file (`uv run pytest tests/security/test_telegram_security.py -q`); run the full suite once, in T030.

**Organization**: by user story from spec.md: US1 (link and ask, P1), US2 (unlinked or invalid use
gets no data, P1), US3 (long answers and groups, P2), US4 (`/new`, P3). Setup and Foundational come
first; the webhook and the final checks are in Polish.

**Dependencies on earlier specs**: none. `/chat`, `current_user`, `create_app`, `tests/chat_fakes.py`
and `enforce_data_policy` already exist (003, 001).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: US1 – US4 from spec.md

---

## Phase 1: Setup

- [X] T001 Add the Telegram settings to src/rag/shared/settings.py: `telegram_bot_token: SecretStr | None = None`, `telegram_webhook_secret: SecretStr | None = None`, `telegram_bot_secret: SecretStr | None = None`, `api_base_url: str = "http://localhost:8000"` (plan Interfaces → Settings). None of them is ever logged.
- [X] T002 [P] Create docstring-only skeletons so later tasks edit rather than create: src/rag/telegram/{`__init__.py`, `base.py`, `service.py`, `telegram_api.py`, `api_client.py`, `redis_links.py`, `memory_links.py`, `messages.py`, `webhook.py`, `__main__.py`} and src/rag/access/{`link_codes.py`, `redis_link_codes.py`}. Each docstring names its spec 006 role (plan "Source layout").

---

## Phase 2: Foundational (blocks every story)

**Purpose**: shared pieces that every story uses. Nothing here changes behaviour a user can see yet.

**Checkpoint**: policy guard, link-code primitives, Telegram protocols and HTTP/Redis adapters exist and import cleanly.

- [X] T003 [P] Add `enforce_channel_policy(data_mode, channel: str) -> None` to src/rag/shared/data_policy.py. It raises `DataPolicyError` when `data_mode == "real"` for any channel, without reading the model config (plan Decisions "Data policy", FR-013). Export it from src/rag/shared/__init__.py.
- [X] T004 [P] Add the `LinkCodeStore` Protocol to src/rag/access/base.py: `put(key: str, user_id: uuid.UUID, ttl_seconds: int) -> None` and `take(key: str) -> uuid.UUID | None` (atomic get-and-delete). Export it from src/rag/access/__init__.py.
- [X] T005 [P] Implement in src/rag/access/link_codes.py: `new_code() -> str` (8 characters from a 32-symbol set with no `0 O 1 I`, drawn with `secrets.choice`) and `hash_code(code: str, key: bytes) -> str` (HMAC-SHA256, hex). Plan Decisions "Link-code storage" and "Code format".
- [X] T006 [P] Implement `InMemoryLinkCodeStore(clock)` in src/rag/access/memory_store.py (the clock is a callable so tests can advance time; `take` deletes the entry) and `RedisLinkCodeStore(client)` in src/rag/access/redis_link_codes.py (`SET telegram:link_code:{key} {user_id} EX ttl` in `put`; `GETDEL` in `take`, returning `None` for a missing or expired key).
- [X] T007 Add `create_link_code(user_id) -> str` and `redeem_link_code(code) -> IssuedToken` to `AccessService` in src/rag/access/service.py. The constructor takes new optional keyword arguments `link_codes: LinkCodeStore | None = None` and `link_key: bytes | None = None`; when either is `None`, both methods raise `AuthError`. Redeem: `take(hash_code(code, link_key))`; if there is no user id, or `store.get_user(uid)` is `None` (deleted user), raise `AuthError`; otherwise return `auth.issue(uid)`. Export the new names from src/rag/access/__init__.py. Existing tests must still pass with the defaults.
- [X] T008 [P] Define the Protocols and value types in src/rag/telegram/base.py: `Update` (`update_id: int`, `chat_id: int`, `chat_type: str`, `text: str | None`), `Link` (frozen dataclass: `token: str`, `session_id: uuid.UUID`), `AskResult` (`status: Literal["ok", "unauthorized", "invalid", "unavailable"]`, `answer: str`), and the Protocols `TelegramApi` (`get_updates(offset, timeout) -> list[Update]`, `send_text(chat_id, text) -> None`), `ApiClient` (`redeem(code) -> tuple[str, int] | None`, returning `(access_token, expires_in)`; `ask(token, question, session_id) -> AskResult`) and `LinkStore` (`get(chat_id) -> Link | None`, `save(chat_id, link, ttl_seconds) -> None`, `delete(chat_id) -> None`).
- [X] T009 [P] Write the fixed bot texts in src/rag/telegram/messages.py: `LINK_FIRST`, `COULD_NOT_LINK` (the same text for a wrong, used or expired code), `LINKED`, `LOGGED_OUT`, `NEW_SESSION`, `TEXT_ONLY`, `INVALID_QUESTION`, `UNAVAILABLE`. None of them depends on data (plan Decisions "Bot-only messages").
- [X] T010 [P] Implement the Bot API client in src/rag/telegram/telegram_api.py: `TelegramBotApi(token, client: httpx.Client)` with `get_updates(offset, timeout)` (`getUpdates`, long poll) and `send_text(chat_id, text)`, which splits the text with the pure function `split_message(text, limit=4096)` (prefers newline boundaries, hard-splits otherwise) and sends each part in order with `sendMessage` and no `parse_mode` (FR-007, FR-008). Export `split_message` for tests.
- [X] T011 [P] Implement `HttpApiClient(base_url, client: httpx.Client, bot_secret)` in src/rag/telegram/api_client.py. `redeem(code)` posts to `/auth/telegram/redeem` with header `X-Bot-Secret` and body `{"code": …}`, returns `(access_token, expires_in)` on 200 and `None` otherwise. `ask(token, question, session_id)` posts to `/chat` with `Authorization: Bearer` and a 120 s timeout (see T034). It maps 200 to `ok` and formats the answer as plain text: the answer, then one line per citation (`- {document_title}: {excerpt}`); 401 → `unauthorized`; 422 → `invalid`; 503, timeouts and any other error → `unavailable`. It never retries `/chat` (plan Decisions "/chat errors").
- [X] T012 [P] Implement `RedisLinkStore(client)` in src/rag/telegram/redis_links.py (hash key `telegram:link:{chat_id}` with fields `token` and `session_id`; `save` sets the TTL to `ttl_seconds`; `get` returns `None` for a missing key) and `InMemoryLinkStore` in src/rag/telegram/memory_links.py for tests (same interface, no TTL).

---

## Phase 3: User Story 1 - Link my Telegram chat and ask a question (Priority: P1) 🎯 MVP

**Goal**: a logged-in user links a chat with a one-time code and gets a cited answer in Telegram.

**Independent Test**: `uv run pytest tests/security/test_telegram_security.py -k "single_use or bot_secret or link_then_ask" -q`

### Tests for User Story 1 (written first, must fail before the code below)

- [X] T013 [US1] Create tests/security/test_telegram_security.py with three tests, each tagged `@pytest.mark.spec("006", "FR-###")`:
  - `test_link_code_is_single_use_and_expires` (FR-003): in-memory access stores with a fake clock. Redeem a code once (token issued), redeem it again (401-equivalent `AuthError`), then issue a second code, advance the clock 301 s and redeem it (fails).
  - `test_redeem_requires_bot_secret` (FR-004): `create_app` with a bot secret set. A missing header and a wrong header each return 401 with the same body, and no token is issued. A correct header with a valid code returns 200.
  - `test_link_then_ask_returns_cited_answer` (FR-007, smoke): `TestClient` on `create_app` with the fake assistant from tests/chat_fakes.py. `HttpApiClient` is built on that test client (it is httpx-based), so the real HTTP path runs. Link a chat, ask "What is our leave policy?", and assert the plain-text reply contains the answer and a citation line.

  Run the file and check that all three fail (the routes do not exist yet).
- [X] T014 [US1] Wire the access side in src/rag/api/main.py and src/rag/access/service.py usage: add `POST /auth/link-code` (Bearer required; 201 `{code, expires_in: 300}`; the existing generic 401 on failure) and `POST /auth/telegram/redeem` (header `X-Bot-Secret`, body `{code}`; 200 `{access_token, token_type, expires_in}`; every failure is 401 with the `/auth/login` body). Compare the secret with `hmac.compare_digest`. Add `bot_secret: str | None = None` to `create_app`; the redeem route is registered only when it is set. In `_build_access_service`, pass `RedisLinkCodeStore` and `jwt_secret` bytes as `link_key`. Plan Interfaces, FR-002, FR-004, FR-005.

### Implementation for User Story 1

- [X] T015 [US1] Implement `BotDeps` (a dataclass: `api`, `links`, `telegram`, `logger`) and `handle_update(update, deps)` in src/rag/telegram/service.py for the linked path and the link commands: `/start` replies `LINK_FIRST`; `/link <code>` calls `api.redeem`, saves `Link(token, uuid4())` with TTL = `expires_in`, replies `LINKED` on success and `COULD_NOT_LINK` on failure; `/logout` deletes the link and replies `LOGGED_OUT` (FR-005, FR-010); plain text on a linked chat calls `api.ask(link.token, text, link.session_id)` and sends the answer (FR-007).
- [X] T016 [US1] Implement `build_deps(settings) -> BotDeps` in src/rag/telegram/__init__.py and re-export `handle_update`, `BotDeps`, `build_deps`. Then implement the polling loop in src/rag/telegram/__main__.py: call `enforce_channel_policy(settings.data_mode, "telegram")` before anything else (FR-013); long-poll `getUpdates` with `timeout=30` and `offset = last update_id + 1`; call `handle_update` per update; back off on Telegram errors. It needs no public URL (FR-017).

**Checkpoint**: `uv run pytest tests/security/test_telegram_security.py -k "single_use or bot_secret or link_then_ask" -q` passes. A linked chat can get a cited answer.

---

## Phase 4: User Story 2 - Unlinked or invalid use gets no data and no hint (Priority: P1)

**Goal**: an unlinked chat, a stale link, and a bad or reused code get fixed replies, and never a hint about accounts, codes or documents.

**Independent Test**: `uv run pytest tests/security/test_telegram_security.py -k "unlinked or another_user or identically or logs" -q`

### Tests for User Story 2 (written first, must fail before the code below)

- [X] T017 [US2] Add four tests to tests/security/test_telegram_security.py, each tagged with its FR:
  - `test_unlinked_chat_gets_no_chat_call` (FR-001): a text message from an unlinked chat replies `LINK_FIRST` and the fake `ApiClient` records zero `ask` calls.
  - `test_telegram_id_cannot_select_another_user` (FR-006): chat A is linked to Alice. A message from unlinked chat B carrying Alice's chat id, or a `from` field naming Bob, gets `LINK_FIRST` and never uses Alice's token. Identity comes only from the stored token's `sub`.
  - `test_no_access_and_no_data_reply_identically` (FR-015): the fake API returns the same `COULDNT_FIND` answer for a no-access question and a no-data question. The bot's reply to both is identical and equals that answer.
  - `test_bot_logs_hold_ids_and_outcomes_only` (FR-014): capture structlog events (`structlog.testing.capture_logs`) for a linked question with a distinctive question string and answer string. Assert neither appears in any captured event value.

  Run the file and check the new tests fail.

### Implementation for User Story 2

- [X] T018 [US2] In src/rag/telegram/service.py: a text message from an unlinked chat replies `LINK_FIRST` without calling `api.ask` (FR-001); a `/chat` result with status `unauthorized` deletes the stored link and replies `LINK_FIRST` (FR-011); the bot sends `AskResult.answer` unchanged for `ok`, so the API's fixed texts are shown as they are (FR-015).
- [X] T019 [US2] Add structured logging in src/rag/telegram/service.py and src/rag/telegram/api_client.py: every event carries `chat_hash` (first 16 hex characters of SHA-256 of the chat id), an `outcome` code and counts. No event carries question, answer or excerpt text (FR-014). Use `get_logger("rag.telegram")` from `rag.shared`.
- [X] T020 [US2] Confirm the error mapping in src/rag/telegram/api_client.py and src/rag/telegram/service.py: `invalid` replies `INVALID_QUESTION`; `unavailable` replies `UNAVAILABLE`; neither retries and neither reveals what failed (plan Decisions "/chat errors").

**Checkpoint**: `uv run pytest tests/security/test_telegram_security.py -q` passes for every test written so far.

---

## Phase 5: User Story 3 - Long answers and group chats behave predictably (Priority: P2)

**Goal**: long answers arrive in order within Telegram's size limit, group messages are ignored, and a non-text message gets a fixed reply.

**Independent Test**: manual check in a test bot chat (spec FR-008, FR-012). No automated test by design (light mode).

- [X] T021 [US3] In src/rag/telegram/service.py: ignore any update whose `chat_type` is `group`, `supergroup` or `channel` (FR-012); an update with no text replies `TEXT_ONLY` and makes no `/chat` call (spec edge case).
- [ ] T022 [US3] Verify the send path in src/rag/telegram/telegram_api.py: a reply of about 4,500 characters arrives as at least two messages, each ≤ 4096 characters, in order (FR-008). Fix `split_message` if the split breaks words or drops text.

**Checkpoint**: manual checks for FR-008 and FR-012 pass in a test bot chat.

---

## Phase 6: User Story 4 - Start a new conversation (Priority: P3)

**Goal**: `/new` starts a fresh session and keeps the link.

**Independent Test**: manual check in a test bot chat (spec FR-009).

- [X] T023 [US4] In src/rag/telegram/service.py: `/new` on a linked chat saves the same token with a new `uuid4()` session id, keeps the TTL, and replies `NEW_SESSION` (FR-009). On an unlinked chat it replies `LINK_FIRST`.

**Checkpoint**: send `/new`, then a question in a test bot chat. The question gets a cited answer, and `/logout` still works afterwards.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: webhook transport, deployment wiring, docs and the final checks.

- [X] T024 Implement the webhook app in src/rag/telegram/webhook.py: a FastAPI `app` with `POST /telegram/webhook`. It checks header `X-Telegram-Bot-Api-Secret-Token` against `telegram_webhook_secret` with `hmac.compare_digest` and returns 401 on any mismatch (FR-016); parses the body into `Update` and calls `handle_update`; calls `enforce_channel_policy` at startup. It runs as its own process (plan Decisions "Webhook placement").
- [X] T025 [P] Add a `set-webhook --url <url>` subcommand to src/rag/telegram/__main__.py that calls Telegram's `setWebhook` with `secret_token` set to `telegram_webhook_secret` (FR-016 setup).
- [X] T026 [P] Add two services to docker-compose.yml: `telegram` (runs `python -m rag.telegram`, polling, for dev) and `telegram-webhook` (runs `uvicorn rag.telegram.webhook:app`, for prod). Both read `.env` and nothing else.
- [X] T027 [P] Update docs/product-brief.md: add the Telegram channel to the architecture and roadmap, and state that it is synthetic-only (CLAUDE.md asks for product-brief updates when decisions change).
- [X] T028 [P] Confirm the boundary rules still hold: `uv run pytest tests/unit/test_module_boundaries.py -q`. `rag.telegram` may import only `rag.shared`, and `rag.api` may still import only `assistant`, `access` and `shared`.
- [X] T029 Run the feature file standalone once more: `uv run pytest tests/security/test_telegram_security.py -q`. Then run `uv run pytest tests/security`.
- [ ] T030 Run the full suite once, as the spec's last step: `uv run ruff check . && uv run mypy src && uv run pytest`. Then walk through plan "How to verify" steps 1–8 by hand, including the `DATA_MODE=real` refusal and the webhook wrong-header 401. Only after every task above is ticked, set spec.md Status to `Implemented` (tests/unit/test_spec_structure.py and test_spec_coverage.py enforce this).

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies; start now.
- **Foundational (Phase 2)**: depends on Setup. Blocks all stories. T003–T006, T008–T012 touch different files and can run in parallel. T007 depends on T004–T006.
- **User stories (Phase 3+)**: depend on Foundational. US1 is the MVP. US2 adds to the same `service.py` as US1, so it runs after US1. US3 and US4 are small edits to `service.py` and run after US2.
- **Polish (Phase 7)**: depends on the stories it wraps: T024 needs US1 (`handle_update`); T030 needs everything.

### Story Dependencies

- **US1 (P1)**: starts after Foundational. Independent.
- **US2 (P1)**: starts after US1 (it changes `service.py` that US1 creates).
- **US3 (P2)**: starts after US2.
- **US4 (P3)**: starts after US2. Independent of US3.

### Within Each Story

- Security tests first (T013, T017), and they must fail before the implementation they cover.
- Access wiring (T014) before the bot's link command (T015).
- Manual-check stories (US3, US4) have no test task by design.

### Parallel Opportunities

- Setup: T002 alone.
- Foundational: T003, T004, T005, T006 together (different files); then T007. T008, T009, T010, T011, T012 together (different files).
- Polish: T025, T026, T027, T028 together.

---

## Parallel Example: Foundational

```bash
# Different files, no dependencies between them:
Task: "T003 enforce_channel_policy in src/rag/shared/data_policy.py"
Task: "T004 LinkCodeStore Protocol in src/rag/access/base.py"
Task: "T005 new_code and hash_code in src/rag/access/link_codes.py"
Task: "T006 link-code stores in src/rag/access/memory_store.py and src/rag/access/redis_link_codes.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1: Setup.
2. Complete Phase 2: Foundational (blocks all stories).
3. Complete Phase 3: US1 (T013–T016).
4. **STOP and VALIDATE**: run the US1 tests, then link and ask in a test bot chat.

### Incremental Delivery

1. Setup + Foundational → the pieces exist.
2. US1 → linked chats get cited answers (MVP).
3. US2 → unlinked, stale and bad-code use is safe (security complete).
4. US3, US4 → long answers, groups, `/new`.
5. Polish → webhook, deployment, docs and final checks.

---

## Follow-up (after US1–US4)

- [X] T031 [US1] Return `telegram_link` (`https://t.me/<bot>?start=<code>`) from `POST /auth/link-code` in src/rag/api/main.py, with `TELEGRAM_BOT_USERNAME` in src/rag/shared/settings.py. FR-018.
- [X] T032 [US1] Make `/start <code>` redeem the code in src/rag/telegram/service.py, and change the "link first" text in src/rag/telegram/messages.py so the user is told to tap the web link, not to type a code.
- [X] T033 [US1] Add the **Connect Telegram** button in web/src/App.tsx with `connectTelegram` in web/src/api.ts. Only a `https://t.me/` link is rendered as a link (FR-018).
- [X] T034 [US2] Raise the bot's `/chat` timeout to 120 s in src/rag/telegram/api_client.py (see plan Decisions).
- [ ] T035 Manual, on a phone: open the web app on the PC's LAN address, tap **Connect Telegram**, open the link, ask "What is our leave policy?". Needs `VITE_API_URL` and `WIDGET_ORIGIN` in `.env` set to that LAN address. Covers FR-002, FR-005, FR-018.
- [ ] T022 and T030 stay open until the manual checks pass; then set spec Status to Implemented.

## Follow-up 2: 24-hour link (FR-019, FR-020)

- [X] T036 Add two tests to tests/security/test_telegram_security.py: `test_bot_link_ends_after_24_hours` (FR-019: a linked chat still gets an answer after its access token expired; after 24 h the renewal is refused and the bot replies `LINK_FIRST`) and `test_refresh_requires_bot_secret_and_live_link` (FR-020: missing or wrong secret, unknown token and unlinked token each get the same 401; a good refresh names the link's user). Run the file and check they fail.
- [X] T037 Access side: `BotLinkStore` Protocol in src/rag/access/base.py, `TelegramGrant` value type, `new_link_token` and `hash_link_token` in src/rag/access/link_codes.py, `InMemoryBotLinkStore(clock)` in src/rag/access/memory_store.py, `RedisBotLinkStore` in src/rag/access/redis_link_codes.py, and `redeem_link_code` / `refresh_bot_link` / `unlink_bot` in src/rag/access/service.py. Export from src/rag/access/__init__.py.
- [X] T038 API: `telegram_link_hours` in src/rag/shared/settings.py; redeem returns `link_token` and `link_expires_in`; add `POST /auth/telegram/refresh` and `POST /auth/telegram/unlink` in src/rag/api/main.py behind the bot secret; wire `RedisBotLinkStore` in `_build_access_service`.
- [X] T039 Bot: `Link` and `Grant` in src/rag/telegram/base.py; `refresh` and `unlink` in src/rag/telegram/api_client.py; store the new fields in src/rag/telegram/redis_links.py and memory_links.py; renew before `/chat` and once after a 401, and revoke on `/logout`, in src/rag/telegram/service.py; the `LINKED` text names the link's hours.
- [ ] T040 Manual: plan "How to verify" step 6a.

## Notes

- Test tasks are only T013 and T017 (security) and the smoke test inside T013. Nothing else is tested automatically, per light mode.
- Each FR tagged in the security file must exist in spec.md. Manual FRs (FR-002, FR-005, FR-008–FR-012, FR-013, FR-016, FR-017) have no tag.
- The 120 s `/chat` timeout and the 300 s link-code TTL come from plan Decisions and Interfaces; change them there first if they move.
- Avoid: a second test file, tests in other folders, and any task that writes to `checklists/`, `research.md`, `data-model.md`, `quickstart.md` or `contracts/` (3-file rule).
