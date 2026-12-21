# Implementation Plan: Chat history (Recent chats)

**Branch**: `014-chat-history` | **Date**: 2026-12-21 | **Spec**: `specs/014-chat-history/spec.md`

## Summary

A new module `history/` stores each website/widget turn in Postgres (`chat_conversations`, `chat_messages`, RLS by
owner). `/chat` saves a turn only when the client sends `save_history: true`; the Telegram bot never does. Four
`/conversations` endpoints list, open, rename/pin and delete. Conversation memory falls back to the saved turns when
Redis has expired. The website gets a left "Recent chats" sidebar; the widget gets a history button that swaps the
panel to the same list.

## Technical Context

- New: `src/rag/history/` (`base.py`, `sql_store.py`, `memory_store.py`, `service.py`), `assistant/history_memory.py`,
  migration `0008_chat_history.py`; frontends `history.ts`, `ChatHistory.tsx`, `history.css` (identical in
  `frontend/website/src` and `frontend/widget/src`).
- Changed: `api/main.py` (`save_history`, endpoints, CORS methods PATCH/DELETE), `assistant/{__init__,factory}.py`,
  website `ChatPage.tsx`, `api.ts`, `main.tsx`, `styles.css`; widget `App.tsx`, `Chat.tsx`, `api.ts`, `embed.tsx`,
  `styles.css`; `tests/conftest.py` (`chat_app` has a history).
- New tests: `tests/security/test_chat_history_security.py`, `tests/unit/api/test_history_smoke.py`.

**New dependencies**: none. **Storage**: two new tables. **LLM tasks used**: none new.

## Constitution Check

| Principle | How this plan complies |
|---|---|
| I. Security invariants | **1** Owner from the token only. **3** App filter + RLS on both tables, each tested alone. **6** One 404 for missing and foreign chats. |
| II. Light testing | One security test file, one smoke test. |
| III. Spec-anchored | Every FR names its test. |
| IV. Module boundaries | `history/` is its own module; the API reaches it through `rag.assistant` (re-exported), keeping `api/` → assistant/access/shared only. |
| V. Data policy | No new model calls; stored text is the user's own. |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| How Telegram is excluded | Client opt-in flag `save_history` | Telegram's client is unchanged and never sends it | A channel claim in the token (more moving parts) |
| Conversation key | PK (`user_id`, `id`) with the client session id | Another user's reused id is a separate row, never a collision or a leak | Global `id` PK (cross-user conflict) |
| Isolation | App `user_id` filter AND RLS `FOR ALL` with `WITH CHECK` | Same two-layer rule as `chunks` | App filter alone |
| Memory for reopened chats | Redis first, then the saved turns | Follow-ups work after the 30-minute TTL; Telegram unchanged | Keep Redis forever |
| Save failure | Logged, answer still returned | History is a convenience | Fail the request |
| Shared UI | One component + CSS copied identically into both frontends | Same pattern as `tokens.css`/`brand.ts` | A shared package (new build setup) |
| Migration number | `0008`, after another branch's `0007_overview_intent` | Keeps one Alembic head | — |

## Data model

- `chat_conversations(user_id uuid FK users, id uuid, title text 1–200, pinned bool, created_at, updated_at,
  PK (user_id, id))`, index (`user_id`, `updated_at DESC`).
- `chat_messages(id bigint identity, user_id, conversation_id, question, answer, kind, note, citations jsonb,
  created_at, FK (user_id, conversation_id) ON DELETE CASCADE)`.
- Both: RLS enabled + forced; policy `user_id = app_current_user()` for `rag_app` (USING and WITH CHECK); owner
  policy; `rag_app` has SELECT, INSERT, UPDATE, DELETE.

## Interfaces

- `POST /chat` body adds `save_history: bool = false`.
- `GET /conversations?q=` → `[{id, title, pinned, created_at, updated_at}]`.
- `GET /conversations/{id}` → summary + `turns: [{question, answer, kind, note, citations, created_at}]`; 404.
- `PATCH /conversations/{id}` `{title?, pinned?}` → summary; 404; 422 for a bad title.
- `DELETE /conversations/{id}` → 204; 404.
- `ChatHistory` (`history/service.py`): `save_turn`, `search`, `get`, `update`, `delete`, `recent_turns`.

## How to verify

1. `uv run alembic upgrade head` (applies 0008), restart the API.
2. Website (`http://localhost/`) and CubexHR (`http://localhost:5174`): ask, start a new chat, reopen the first one
   from Recent chats, ask a follow-up; search, pin, rename, delete.
3. Ask in Telegram: the chat does not appear in Recent chats.
4. `uv run pytest tests/security/test_chat_history_security.py tests/unit/api/test_history_smoke.py -q`.
