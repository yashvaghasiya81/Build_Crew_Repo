# Implementation Plan: "Which documents can I access?"

**Branch**: `013-my-documents` | **Date**: 2026-12-21 | **Spec**: `specs/013-my-documents/spec.md`

## Summary

A fifth intent label, `catalog`. The assistant then asks retrieval for the user's visible documents (one SQL
query with the app ACL filter, inside a `user_session` so RLS applies) and writes the list in code: titles
grouped by area (HR, IT, Sales, Finance, private notes, Google Drive …). No answer-model call, no cache.

## Technical Context

- Changed: `shared/types.py` (`IntentLabel`, `VisibleDocument`), `shared/audit.py`, `routing/service.py`
  (instruction), `retrieval/{base,pg_search,service}.py` (`documents`, `list_documents`), `assistant/{base,service,
  responses}.py`, `api/main.py` (route literal), migration `0006_catalog_intent.py` (audit intent check),
  `evals/dataset.py`, `evals/scorers/routing.py` (route list).
- New tests: `tests/security/test_catalog_acl.py`, `tests/unit/assistant/test_catalog_route.py`.

**New dependencies**: none. **Storage**: no new table. **LLM tasks used**: `intent` only.

## Constitution Check

| Principle | How this plan complies |
|---|---|
| I. Security invariants | **3** The document query carries the app ACL filter and runs as `rag_app` with RLS (`documents_acl`); each layer tested alone. **2** The list is never cached. **5** It passes the output guardrail. **6** Forbidden titles are absent, not marked. |
| II. Light testing | One security test file (two layers) and one smoke test of the route. |
| III. Spec-anchored | Every FR names its test. |
| IV. Module boundaries | Retrieval owns the query; the assistant reaches it through `RetrieveStep`. |
| V. Data policy | Titles only; no document text, no new LLM call. |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| How to detect the question | New intent label `catalog` | The intent model already classifies every question; works in any phrasing and language | Keyword match (brittle); a separate model call (slower) |
| Who writes the answer | Code, from the titles | Exact, fast, no document text to a model | Answer model (could invent or drop titles) |
| Where the query lives | `retrieval/` (`PgChunkSearch.documents`) | Same ACL filter and session as search | Assistant running SQL itself (breaks module rule) |
| Caching | None | A cheap query; avoids stale lists after an access change | Cache with `acl_version` |

## Data model

No new table. Migration `0006` widens `audit_log_intent_check` to allow `catalog`.

## Interfaces

- `PgChunkSearch.documents(session, user) -> list[VisibleDocument]`, `Retriever.list_documents(user)`.
- `/chat` may return `route: "catalog"`, `kind: "answer"`, no citations.
- `GET /suggestions` (signed in) -> `list[str]`, 0 to 3 example questions (FR-013), written in code by
  `ChatAssistant.suggestions(user)`; no model call, not cached.

## How to verify

1. `uv run alembic upgrade head` (applies 0006), restart the API.
2. As alice, bob, carol, dave ask "Which policies do I have access to?"; compare with `docs/MANUAL_TESTING.md`.
3. `uv run pytest tests/security/test_catalog_acl.py tests/unit/assistant/test_catalog_route.py -q`.
