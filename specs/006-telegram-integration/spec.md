# Feature Specification: Telegram integration (link-code login, direct-message Q&A)

**Feature Branch**: `006-telegram-integration`

**Created**: 2026-12-18

**Status**: In Progress

**Input**: User description: "Connect the RAG assistant to Telegram direct messages. Users link their Telegram chat to their existing web account with a one-time code, then ask questions the same way as in the web widget. Synthetic data only."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Link my Telegram chat to my account and ask a question (Priority: P1)

Alice logs in to the web widget and asks for a link code. She sends `/link <code>` to the bot once. The bot
now holds her session for that chat. She asks "What is our leave policy?" in Telegram and gets the same cited
answer she would get in the widget.

**Why this priority**: This is the whole feature. Without linking and asking, nothing else is useful.

**Independent Test**: `uv run pytest tests/security/test_telegram_security.py -k smoke` with a fake Telegram API and a fake `/chat`.

**Acceptance Scenarios**:

1. **Given** Alice is logged in on the widget and has a valid link code, **When** she sends `/link <code>` to the bot, **Then** the bot confirms the link and the code can no longer be used.
2. **Given** Alice's chat is linked, **When** she asks "What is our leave policy?", **Then** she receives the answer and its citation as plain text.
3. **Given** Alice's chat is linked, **When** she sends `/logout`, **Then** the stored session is deleted and her next message gets the "link first" reply.

---

### User Story 2 - Unlinked or invalid use gets no data and no hint (Priority: P1)

Someone who has not linked an account, or who uses an expired or already-used code, sends messages to the bot. They get fixed replies that reveal nothing about accounts, codes or documents, and the bot never calls the question endpoint for them.

**Why this priority**: The bot is a new public entry point. Its failure cases must not leak access or data.

**Independent Test**: `uv run pytest tests/security/test_telegram_security.py`.

**Acceptance Scenarios**:

1. **Given** a chat with no linked session, **When** it sends a question, **Then** the bot replies with the fixed "link first" message and no request reaches `/chat`.
2. **Given** a link code that was already used or is older than 5 minutes, **When** it is sent with `/link`, **Then** the bot replies with the same generic "could not link" message as for a wrong code.
3. **Given** a linked chat whose stored session has expired, **When** it sends a question, **Then** the bot clears the stored session and replies with the "link first" message.

---

### User Story 3 - Long answers and group chats behave predictably (Priority: P2)

A long answer arrives split into several Telegram messages, each within Telegram's size limit, in order. Messages in group chats are ignored.

**Why this priority**: Needed for a usable bot, but does not change access control.

**Independent Test**: Manual check in a test bot chat.

**Acceptance Scenarios**:

1. **Given** an answer longer than 4096 characters, **When** the bot replies, **Then** it sends several messages, each at most 4096 characters, in the original order.
2. **Given** the bot is added to a group chat, **When** someone posts there, **Then** the bot does not reply.

---

### User Story 4 - Start a new conversation (Priority: P3)

A linked user sends `/new` to begin a fresh conversation without losing the link.

**Why this priority**: Convenience only.

**Independent Test**: Manual check in a test bot chat.

**Acceptance Scenarios**:

1. **Given** a linked chat with earlier turns, **When** the user sends `/new`, **Then** the next question starts a new session and the link is kept.

---

### Edge Cases

- What happens when the bot receives a message with no text (photo, sticker)? It replies with a fixed "text questions only" message and makes no `/chat` call.
- What happens when `/chat` returns 401 (token expired or revoked)? The stored token is cleared and the user is asked to link again.
- What happens when a question is refused, unclear or has no answer? The bot shows the same text the widget shows for that outcome.
- What happens when the Telegram API is unavailable? The bot retries with backoff and logs only the error code.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: IF a direct message comes from a chat with no linked session, THEN THE SYSTEM SHALL reply with the fixed "link first" message and SHALL NOT call `POST /chat`. — *Test*: `tests/security/test_telegram_security.py::test_unlinked_chat_gets_no_chat_call`
- **FR-002**: WHEN a logged-in user requests a link code, THE SYSTEM SHALL return one random 8-character code valid for 5 minutes and SHALL store only a hash of it. — *Test*: smoke (covered by FR-003 test)
- **FR-003**: IF a link code is used a second time, is older than 5 minutes, or is wrong, THEN THE SYSTEM SHALL return the same generic "could not link" response and issue no token. — *Test*: `tests/security/test_telegram_security.py::test_link_code_is_single_use_and_expires`
- **FR-004**: IF the redeem request lacks the correct bot secret, THEN THE SYSTEM SHALL return 401 and issue no token; the secret SHALL be compared in constant time. — *Test*: `tests/security/test_telegram_security.py::test_redeem_requires_bot_secret`
- **FR-005**: WHEN a link code is redeemed with the correct bot secret, THE SYSTEM SHALL issue a JWT for the user the code was created for, without group claims, and SHALL store it for that Telegram chat with a time-to-live equal to the token lifetime. — *Test*: smoke (covered by the smoke test)
- **FR-006**: IF a message field, request body, or token claim names a user other than the one in the linked token's `sub`, THEN THE SYSTEM SHALL ignore it. — *Test*: `tests/security/test_telegram_security.py::test_telegram_id_cannot_select_another_user`
- **FR-007**: WHEN a linked chat sends a text question, THE SYSTEM SHALL send it to `POST /chat` with that chat's token and session id, and SHALL send the returned answer and citations as plain text (no Markdown or HTML parsing). — *Test*: `tests/security/test_telegram_security.py::test_link_then_ask_returns_cited_answer` (smoke)
- **FR-008**: WHEN a reply is longer than 4096 characters, THE SYSTEM SHALL split it into consecutive messages of at most 4096 characters each. — *Test*: manual
- **FR-009**: WHEN a linked user sends `/new`, THE SYSTEM SHALL start a new session id for that chat and keep the link. — *Test*: manual
- **FR-010**: WHEN a user sends `/logout`, THE SYSTEM SHALL delete the stored token and session for that chat and reply with the "link first" message. — *Test*: manual
- **FR-011**: IF a `/chat` call returns 401, THEN THE SYSTEM SHALL delete the stored token and ask the user to link again. — *Test*: manual
- **FR-012**: WHILE a message comes from a group or channel chat, THE SYSTEM SHALL ignore it. — *Test*: manual
- **FR-013**: IF the configured `DATA_MODE` is `real`, THEN THE SYSTEM SHALL refuse to start the bot. — *Test*: manual
- **FR-014**: IF the bot writes a log line for a message, THEN THE SYSTEM SHALL exclude the question text, answer text and citation excerpts, and SHALL include only ids, outcome codes and counts. — *Test*: `tests/security/test_telegram_security.py::test_bot_logs_hold_ids_and_outcomes_only`
- **FR-015**: IF `/chat` answers with refused, unclear, no-answer or withheld, THEN THE SYSTEM SHALL show the same text the web widget shows for that outcome, so that no access and no data look identical. — *Test*: `tests/security/test_telegram_security.py::test_no_access_and_no_data_reply_identically`
- **FR-016**: WHERE webhook mode is enabled, THE SYSTEM SHALL accept an update only if it carries the configured webhook secret token. — *Test*: manual
- **FR-017**: WHEN the bot starts in polling mode, THE SYSTEM SHALL run without a public URL. — *Test*: manual
- **FR-018**: WHEN the link-code response is returned, THE SYSTEM SHALL include a `t.me/<bot>?start=<code>` link, so that tapping it sends `/start <code>` to the bot and links the chat with no typing (the user never sees a password in Telegram). — *Test*: manual

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 1 | Identity from JWT `sub` only; groups from DB | IF a Telegram chat ID, body field or token claim names another user, THEN THE SYSTEM SHALL ignore it (FR-006). | `test_telegram_security.py::test_telegram_id_cannot_select_another_user` |
| 6 | "No access" looks the same as "no data" | IF `/chat` returns an access-denied or no-data outcome, THEN THE SYSTEM SHALL show the same text as the widget for that outcome (FR-015). | `test_telegram_security.py::test_no_access_and_no_data_reply_identically` |
| — | Logs carry no question or answer text (003 FR-007) | IF the bot logs a message, THEN THE SYSTEM SHALL exclude question and answer text (FR-014). | `test_telegram_security.py::test_bot_logs_hold_ids_and_outcomes_only` |

Link-code single use and redeem authentication (FR-003, FR-004) protect the identity path and are tested in the same file.

### Data Policy

- Data used by this feature: synthetic only. `DATA_MODE=real` is refused at startup (FR-013), because Telegram's servers see every reply.
- LLM calls made: none directly. The bot calls `POST /chat`, which uses the existing intent, SQL and answer tasks in `configs/models.yaml`.

### Key Entities *(include if feature involves data)*

- **Link code**: A one-time code issued to a logged-in user. Stores a hash of the code, the user id, the expiry time and whether it was used.
- **Telegram link**: One Telegram direct-message chat mapped to one user's token and current session id. Expires with the token.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A user can link a chat and receive a cited answer in under 2 minutes from the first step.
- **SC-002**: In the security test run, 0 requests reach the question endpoint from unlinked chats.
- **SC-003**: Every link code is refused on its second use and after 5 minutes.
- **SC-004**: Bot logs contain 0 question or answer strings in the test run.
- **SC-005**: 100% of replies stay within Telegram's 4096-character limit per message.

## Assumptions

- Only direct messages are supported in this version; group and channel chats are out of scope.
- Users already have a web account; the bot does not create accounts.
- Token lifetime and Redis are the existing settings, so the bot's stored token expires with the web token.
- The bot uses the existing `POST /chat` contract unchanged; its answers keep all guardrail checks.
- Telegram's Bot API is used as is; the bot holds one bot token from the environment.
- Synthetic data only for this build; real-data use needs a separate policy decision.
