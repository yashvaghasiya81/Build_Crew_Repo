# Feature Specification: Chat history (Recent chats)

**Feature Branch**: `014-chat-history`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "show chat history in our chatbot, like a Recent Chats sidebar, in every widget (website and
CubexHR chatbot) but not in Telegram; the Telegram bot doesn't need history."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Go back to an earlier chat (Priority: P1)

A signed-in user on the website or in the CubexHR chatbot sees a "Recent chats" list: a search box, pinned chats,
then chats grouped as Today, Yesterday and by date. Clicking a chat opens it with its questions, answers and sources,
and the user can keep asking in it.

**Why this priority**: users lose their answers when they start a new chat or reload the page.

**Independent Test**: Alice asks a question, starts a new chat, opens the first one from the list, and sees her
question and answer; a follow-up there still knows the earlier question.

**Acceptance Scenarios**:

1. **Given** Alice asked a question on the website, **When** she looks at Recent chats, **Then** the chat is listed
   under Today, titled with her first question.
2. **Given** a saved chat older than the 30-minute conversation memory, **When** Alice opens it and asks a
   follow-up, **Then** the follow-up is answered with the earlier turns as context.
3. **Given** Alice's chats, **When** she searches, pins, renames or deletes one, **Then** the list shows the change.

### User Story 2 - Private to each user (Priority: P1)

**Acceptance Scenarios**:

1. **Given** Alice's chat id, **When** Bob lists, opens, renames or deletes it, **Then** he gets the same "not found"
   as for a chat that does not exist, and Alice's chat is unchanged.

### User Story 3 - Telegram is not saved (Priority: P2)

**Acceptance Scenarios**:

1. **Given** Alice asks in Telegram, **When** she opens Recent chats on the website, **Then** that chat is not there.

### Edge Cases

- A save failure never fails the answer; the chat just does not appear in the list.
- Opening a chat that was deleted elsewhere refreshes the list instead of showing an error.
- Signing out (or another user signing in to the widget) never shows the previous user's chat.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: WHEN `/chat` is called with `save_history: true` and a `session_id`, THE SYSTEM SHALL save the question
  and the guarded answer, its kind, note and citations (title, excerpt, kind) under that session id as the user's
  conversation, titled with its first question (one line, at most 80 characters). — *Test*:
  `tests/unit/api/test_history_smoke.py` (smoke)
- **FR-002**: IF saving the turn fails, THEN THE SYSTEM SHALL still return the answer and log the failure without
  its text. — *Test*: smoke (FR-001 test)
- **FR-003**: WHEN `/chat` is called without `save_history` (the Telegram bot never sends it), THE SYSTEM SHALL NOT
  save the turn. — *Test*: `tests/security/test_chat_history_security.py::test_telegram_chats_are_not_saved`
- **FR-004**: THE SYSTEM SHALL offer `GET /conversations` (optional `q` search over titles, questions and answers;
  pinned first, then most recent; at most 100), `GET /conversations/{id}`, `PATCH /conversations/{id}`
  (`title` 1–80 characters, `pinned`) and `DELETE /conversations/{id}`. — *Test*: smoke (FR-001 test)
- **FR-005**: WHEN any history call runs, THE SYSTEM SHALL take the owner from the token's `sub` only, filter by
  `user_id` in the app query AND run as `rag_app` inside a `user_session` so the RLS policy
  `user_id = app_current_user()` applies to reads and writes; each layer alone SHALL keep one user's history from
  another, and a session id reused by another user SHALL be a separate conversation. — *Test*:
  `tests/security/test_chat_history_security.py::test_other_user_cannot_list_read_change_or_delete_a_conversation`,
  `tests/security/test_chat_history_security.py::test_rls_alone_hides_and_refuses_other_users_rows`,
  `tests/security/test_chat_history_security.py::test_app_filter_alone_hides_other_users_rows`
- **FR-006**: IF a conversation does not exist or belongs to another user, THEN THE SYSTEM SHALL answer the same
  404 "Conversation not found". — *Test*: FR-005 API test
- **FR-007**: THE website and the widget SHALL show the Recent chats list (search, Pinned, Today, Yesterday, by
  date; a menu per chat to pin, rename, delete), open a chat into the conversation, and render every title and
  message as text, never HTML. — *Test*: manual (`docs/MANUAL_TESTING.md`)
- **FR-008**: WHEN the Redis conversation memory of a session is empty, THE SYSTEM SHALL use the last saved turns
  of that user's conversation with the same id as conversation memory. — *Test*: smoke (FR-001 test)

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 1 | Identity from the JWT `sub` only | FR-005: the owner is never read from the request body or path. | `test_chat_history_security.py::test_other_user_cannot_list_read_change_or_delete_a_conversation` |
| 3 | App filter AND RLS (applied to the new history tables) | FR-005 | `test_chat_history_security.py::test_rls_alone_hides_and_refuses_other_users_rows`, `test_chat_history_security.py::test_app_filter_alone_hides_other_users_rows` |
| 6 | "No access" looks like "no data" | FR-006 | `test_chat_history_security.py::test_other_user_cannot_list_read_change_or_delete_a_conversation` |

Invariant 2 is unchanged: a reopened chat has history, so its answers are not cached. Invariants 4 and 5 are
unchanged: saved turns are passed as earlier turns, exactly like Redis memory.

### Data Policy

- Data stored: the user's own questions and the guarded answers and citation excerpts they were shown, readable only
  by that user. No chunk or document ids.
- LLM calls made: none new. Saved turns reach the intent and answer models only as conversation memory, as before.

### Key Entities

- **Conversation**: (`user_id`, `id`), title, pinned, created/updated time.
- **Message**: one question with its guarded answer, kind, note and citations.

## Success Criteria *(mandatory)*

- **SC-001**: A chat asked on the website or in the widget appears in Recent chats right after the answer.
- **SC-002**: No user can see or change another user's chats, through the API or directly as `rag_app`.

## Assumptions

- History shows what the user was shown at the time; a later access change does not rewrite old answers.
- The list shows the 100 most recent chats (pinned first); older ones are found by search.
