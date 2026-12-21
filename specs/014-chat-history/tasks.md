# Tasks: Chat history (Recent chats)

**Input**: `specs/014-chat-history/spec.md`, `specs/014-chat-history/plan.md`

**Tests**: LIGHT MODE. One security test file (invariants 1, 3, 6 and the Telegram rule) and one smoke test.

## Phase 1: Foundational

- [X] T001 Migration `0008_chat_history.py`: two tables, RLS forced, grants to `rag_app`
- [X] T002 `history/` module: store Protocol, SQL store (app `user_id` filter), in-memory store, `ChatHistory` (FR-001, FR-005)

## Phase 2: User Stories 1–3

- [X] T003 API: `save_history` on `/chat`, `/conversations` endpoints, one 404, CORS PATCH/DELETE (FR-001–FR-004, FR-006)
- [X] T004 `HistoryBackedConversation` memory fallback, wired in the factory (FR-008)
- [X] T005 [P] Security test `tests/security/test_chat_history_security.py` (FR-003, FR-005, FR-006)
- [X] T006 [P] Smoke test `tests/unit/api/test_history_smoke.py` (FR-001, FR-002, FR-004, FR-008)
- [X] T007 Website: Recent chats sidebar (drawer on narrow screens), open/new/delete (FR-007)
- [X] T008 Widget: history button and list in the panel, host mode included (FR-007)

## Phase 3: Polish

- [X] T009 Add the history checks to `docs/MANUAL_TESTING.md`

## Dependencies

T001 → T002 → T003–T004 → T005–T009.
