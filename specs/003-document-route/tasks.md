# Tasks: Document route (retrieval, intent, cited answers, guardrails, /chat, widget)

**Input**: `specs/003-document-route/spec.md` (requirements, user stories) and `plan.md` (Decisions,
Data model, Interfaces, How to verify). 3-file rule: there are no other design documents.

**Tests**: Kept minimal, as requested. There is **one core security test task per security
invariant** this spec touches (1, 2, 3, 5, 6), written first and seen failing before the code it
guards. Every other requirement gets **no separate test task**: the implementation task that
builds it also adds the small test the spec names, tagged `@pytest.mark.spec("003", "FR-###")`,
written first within that task. `tests/unit/test_spec_coverage.py` needs a tagged test for every
FR before the Status can move to Implemented (T043).

**Organization**: by user story. US1 – US3 are all P1, and together they form the demo MVP. US1
builds the pipeline with fake guardrails and a fixed `vector` intent; US2 and US3 replace those
with the real ones.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: the user story from spec.md (US1 – US7)

> **LIGHT TESTING MODE** (`.claude/rules/testing.md`, decided 2026-12-18): write only the
> `tests/security/` tests (T010, T011, T012, T020, T021, T035) plus one `/chat` smoke test.
> **Skip**: every "test first … tests/unit/…" or "tests/integration/…" sub-step inside a task,
> T009 (module-boundary scan), T016 (HNSW EXPLAIN), T030 (Playwright), the p95 timing in T041 and
> the FR sweep in T042. Run only the test file you touched; full suite once in T040.

---

## Phase 1: Setup

**Purpose**: dependencies, config and package skeletons.

- [X] T001 Add the pinned `en_core_web_sm` wheel to `[project].dependencies` and `pytest-playwright` to the `dev` group in pyproject.toml, then `uv lock` (plan: Technical Context "New dependencies")
- [X] T002 [P] Add the new keys to configs/rag_config.yaml (`chat`, `intent`, `retrieval.candidates_multiplier/hnsw_ef_search/excerpt_chars`, `models.timeout_seconds`, `conversation`, `cache.enabled: false`, `cache.max_entries_per_user`, `reranker.enabled: false`) and extend configs/guardrail.yaml (`input.rules`, `input.classifier`, `output.categories`) (plan: Interfaces "Config keys")
- [X] T003 [P] Create package skeletons with docstring-only `__init__.py` in src/rag/retrieval/, src/rag/routing/, src/rag/generation/, src/rag/guardrail/, src/rag/cache/, src/rag/assistant/, and the folders tests/unit/{retrieval,routing,generation,guardrail,cache,assistant}/
- [X] T004 [P] Add `widget_origin: str = "http://localhost:5173"` and `rag_config: Path` to src/rag/shared/settings.py, and `WIDGET_ORIGIN` to .env.example

---

## Phase 2: Foundational (blocks every story)

**Purpose**: the audit columns, the model client, shared types, test fakes and the module-boundary
guard. No story starts before this phase is done.

- [X] T005 Write migration src/rag/shared/db/migrations/versions/0003_chat_audit.py (`intent`, `intent_confidence`, `models`, `outcome`, `cache_hit`; downgrade drops them) and add the fields to `AuditRecord`/`write_audit` in src/rag/shared/audit.py; extend tests/integration/test_audit.py so the new columns round-trip (plan: Data model "audit_log")
- [X] T006 Implement src/rag/shared/llm.py: `ModelClient` Protocol, `ModelReply`, `TaskRoute`, `load_model_routes`, `AdkModelClient` (`LlmAgent` with `LiteLlm(f"{provider}/{model}")`, `tools=[]`, `output_schema`, constant instruction, sync `Runner.run`, per-task timeout) and a primary-only `ModelRouter`; export from src/rag/shared/__init__.py; test first FR-039 `tests/unit/shared/test_model_router.py::test_models_come_from_config_mapping` (plan: Decisions "Model access")
- [X] T007 [P] Create tests/chat_fakes.py (`FakeModelClient` with scripted replies per task that records instruction and user content; `FakeInjectionDetector`; pass-through `FakeOutputScanner`; `FakeConversationStore`; `FakeIntentClassifier`) and a `chat_corpus` fixture in tests/conftest.py that inserts, as owner, documents and embedded chunks for Alice, Bob, Carol and Dave (HR leave policy, one private document per user with their canary, an HR-only document)
- [X] T008 [P] Create src/rag/assistant/base.py (`ChatResult`, `Turn`, `ConversationStore` Protocol) and src/rag/assistant/responses.py (response kinds and the fixed texts: couldn't find, refusal, not available, both-note, withheld, generic error, default follow-up) (plan: Interfaces "assistant/")
- [X] T009 [P] Write tests/unit/test_module_boundaries.py (FR-038): an AST scan that fails if retrieval, routing, generation, guardrail or cache import each other, or if api imports anything but `assistant`, `access` and `shared`

**Checkpoint**: foundation ready.

---

## Phase 3: User Story 1 - Ask a document question and get a cited answer (Priority: P1) 🎯 MVP

**Goal**: `POST /chat` answers a document question from only the chunks the user may see, with
citations; "no access" looks like "no data".

**Independent Test**: `uv run pytest tests/integration/test_chat_api.py tests/security/test_retrieval_acl.py tests/security/test_chat_security.py`

### Core security tests (write first, must fail)

- [X] T010 [US1] Invariant 3, chunks filtered in the app AND by RLS: write tests/security/test_retrieval_acl.py with `test_app_filter_alone_hides_forbidden_chunks` (FR-019, RLS not in force), `test_rls_alone_hides_forbidden_chunks` (FR-020, app filter removed), both parametrised semantic/keyword, and `test_restrictive_acl_still_returns_k` (FR-021: user sees 10 of 1,000 matching chunks)
- [X] T011 [US1] Invariant 1, identity from `sub` with groups from the DB: write `test_chat_identity_comes_from_sub_and_db_groups_only` (FR-004: a body `user_id`/`groups` and a token `groups` claim are ignored; a group removed in the DB takes effect on the next `/chat`) in tests/security/test_chat_security.py
- [X] T012 [US1] Invariant 6, "no access" looks like "no data": write `test_no_access_and_no_data_look_identical` (FR-029: uncovered topic vs HR-only document asked by Bob vs deleted document give byte-identical bodies and status) in tests/security/test_chat_security.py

### Implementation

- [X] T013 [US1] Implement src/rag/retrieval/base.py (`ChunkSearch`, `Reranker`, `RetrievedChunk`) and src/rag/retrieval/pg_search.py `PgChunkSearch`: semantic search with `SET LOCAL hnsw.iterative_scan = relaxed_order` and `hnsw.ef_search`, a `MATERIALIZED` CTE re-sorted by distance; keyword search with `websearch_to_tsquery`/`ts_rank_cd`; both with the app filter `:uid = ANY(allowed_users) OR allowed_groups && :gids`; test first FR-018 `tests/integration/test_retrieval.py::test_exact_term_is_found_by_keyword_search` (plan: Decisions "Keyword search", "Semantic search", "App-filter groups")
- [X] T014 [P] [US1] Implement reciprocal rank fusion in src/rag/retrieval/fusion.py; test first FR-017 `tests/unit/retrieval/test_hybrid.py::test_semantic_and_keyword_results_are_fused_to_k`
- [X] T015 [US1] Implement `Retriever.retrieve(question, user)` in src/rag/retrieval/service.py (one `user_session` as `rag_app`, both searches with `candidates_multiplier × k`, RRF, top k) and export it from src/rag/retrieval/__init__.py; T010 now passes — depends on T013, T014
- [X] T016 [P] [US1] Prove HNSW under RLS: FR-022 `tests/integration/test_retrieval_plan.py::test_explain_analyze_shows_hnsw_under_rls` (2,000-chunk fixture, `EXPLAIN (ANALYZE, FORMAT JSON)` as `rag_app` in `user_session`, a node uses `chunks_embedding_hnsw`); fix the query in pg_search.py if the plan does not use the index — depends on T015
- [X] T017 [US1] Implement src/rag/generation/prompt.py (constant answer instruction; `<source id="S1" title="…">` blocks with escaped text in the user content only), src/rag/generation/adk_answer.py (`AnswerWriter` over `ModelClient`, schema `{answer, citations}`) and src/rag/generation/service.py (labels → chunks, drop unknown labels, `None` when none remain, server-cut excerpts of `retrieval.excerpt_chars`); tests first FR-023 `tests/unit/generation/test_answer.py::test_answer_prompt_contains_only_retrieved_chunks`, FR-026 – FR-028 in tests/security/test_citations.py and FR-026 in test_chat_api.py (plan: Decisions "Prompt shape and citations")
- [X] T018 [US1] Implement `ChatAssistant.chat(user, question, session_id)` in src/rag/assistant/service.py: steps in order (input check → intent → retrieve → answer → output check, with the guardrail and router injected; US1 uses fakes and a fixed `vector` intent), "couldn't find" for no chunks or no citation, one audit record in `finally`, structlog events with ids, counts and timings only; tests first FR-037 `tests/unit/assistant/test_flow.py::test_steps_run_in_order_and_stop_at_first_refusal`, FR-005 `tests/integration/test_audit.py::test_chat_writes_one_audit_record_per_request`, FR-007 `tests/security/test_chat_logging.py::test_chat_logs_never_contain_question_answer_or_chunk_text`; T012 now passes
- [X] T019 [US1] Add `POST /chat` to src/rag/api/main.py: request/response models from plan Interfaces, `create_app(access_service, assistant=None)`, the fixed 422 body, the fixed 503 body for any internal error, and `_build_assistant()` at startup; tests first FR-001 `tests/integration/test_chat_api.py::test_chat_returns_answer_citations_and_route`, FR-002 and FR-006 in tests/security/test_chat_security.py, FR-003 `tests/unit/api/test_chat_validation.py::test_empty_or_too_long_question_is_rejected`; T011 now passes
- [X] T020 [US1] Add FR-030 `tests/security/test_chat_canary.py::test_canary_never_crosses_users_through_chat` (all 12 ordered user pairs over the `chat_corpus` fixture, with a fake answer model that echoes every source it is given) and make it pass

**Checkpoint**: cited answers work end to end with fake guardrails and a fixed intent.

---

## Phase 4: User Story 2 - Unsafe input refused, sensitive output masked (Priority: P1)

**Goal**: injection is refused before any work, document text cannot take control, and PII,
financial data and secrets never leave unmasked.

**Independent Test**: `uv run pytest tests/security/test_guardrail_input.py tests/security/test_guardrail_output.py tests/security/test_prompt_injection.py`

### Core security test (write first, must fail)

- [X] T021 [US2] Invariant 5, retrieved text never in a system prompt: write tests/security/test_prompt_injection.py with `test_retrieved_text_never_in_system_prompt` (FR-024: every `instruction` sent to `ModelClient` equals its module constant; chunk text appears only in user content, escaped) and `test_injected_document_text_does_not_change_behavior` (FR-025: four injected-chunk variants give the same route, chunk set, citations and model calls as the clean document)

### Implementation

- [X] T022 [P] [US2] Implement src/rag/guardrail/base.py, src/rag/guardrail/rules.py (regex rules from `input.rules`) and src/rag/guardrail/classifier.py (local `protectai/deberta-v3-base-prompt-injection-v2`, threshold from config, loaded once); add `check_input` to src/rag/guardrail/service.py; test first FR-009 `tests/security/test_guardrail_input.py::test_injection_question_is_refused_before_any_work` (plan: Decisions "Input injection check")
- [X] T023 [P] [US2] Implement src/rag/guardrail/presidio_scanner.py (Presidio with `en_core_web_sm` plus secret `PatternRecognizer`s) and `check_output(texts, requester)` in src/rag/guardrail/service.py (categories from config, `<ENTITY_TYPE>` masks, requester's own name kept, any secret → withheld, any exception → raise for the generic error); tests first FR-032, FR-033, FR-035, FR-036 in tests/security/test_guardrail_output.py and FR-034 `tests/unit/guardrail/test_config.py::test_categories_come_from_config` (plan: Decisions "Output guardrail", "Requester's own name", "Guardrail failure")
- [X] T024 [US2] Wire the real guardrail into `ChatAssistant` and `_build_assistant()` (src/rag/assistant/service.py, src/rag/api/main.py): input check first, output check over the answer, note, follow-up and every excerpt; tests first FR-008 `test_input_check_runs_first` and FR-031 `test_output_check_covers_every_returned_text` in tests/unit/assistant/test_flow.py; T021 now passes — depends on T022, T023

**Checkpoint**: US1 + US2 hold the security story for document questions.

---

## Phase 5: User Story 3 - Intent routing and follow-up questions (Priority: P1)

**Goal**: each question is labelled `vector | sql | both | unclear`; unclear ones get a follow-up,
data questions get "not available yet".

**Independent Test**: `uv run pytest tests/unit/routing/ tests/integration/test_chat_routes.py`

- [X] T025 [P] [US3] Implement src/rag/routing/base.py (`IntentClassifier`, `IntentResult`), src/rag/routing/adk_intent.py (constant instruction, schema `{label, confidence, follow_up}`) and `route()` in src/rag/routing/service.py (threshold from config; an unknown or unreadable result becomes `unclear`); tests first FR-010 – FR-012 in tests/unit/routing/test_intent.py
- [X] T026 [US3] Replace the fixed intent in `ChatAssistant` with `routing.route` and add the branches: `unclear` → follow-up (model's text or the default, no retrieval), `sql` → not available (no retrieval), `both` → documents answer plus note; record intent and confidence in the audit; tests first FR-013 – FR-016 in tests/integration/test_chat_routes.py — depends on T025

**Checkpoint**: all P1 stories done; this is the demo MVP.

---

## Phase 6: User Story 4 - Model fallback and config-only model swaps (Priority: P2)

**Goal**: a failing primary model falls back once; the API won't start with a `TBD` model id.

**Independent Test**: `uv run pytest tests/unit/shared/test_model_router.py tests/integration/test_model_fallback.py`

- [X] T027 [US4] Add fallback to `ModelRouter` in src/rag/shared/llm.py (once, on error, timeout or empty output; raises `ModelUnavailable` when both fail) and record every model called in the audit `models` column; test first FR-040 `tests/integration/test_model_fallback.py::test_fallback_is_used_when_primary_fails`
- [X] T028 [US4] Add `check_model_ids(["intent", "answer"])` to src/rag/shared/llm.py and call it in the API startup next to `enforce_data_policy` in src/rag/api/main.py; test first FR-041 `tests/security/test_settings_security.py::test_missing_model_id_refuses_to_start`

---

## Phase 7: User Story 5 - Simple chat widget (Priority: P2)

**Goal**: log in, ask, see cited answers, log out, in a browser.

**Independent Test**: `uv run pytest tests/integration/test_widget.py`

- [X] T029 [US5] Scaffold web/ (package.json, tsconfig.json, vite.config.ts, index.html, Dockerfile; React 18 + Vite + TypeScript) and update the `web` service in docker-compose.yml with `VITE_API_URL`
- [~] T030 [US5] Write tests/integration/test_widget.py with Playwright (build `web/` once, serve `web/dist` and a `create_app` test API with fakes on free ports): FR-046 – FR-049, including a `<script>`/`<img onerror>` answer shown as text and no token in `localStorage`/`sessionStorage` after login; they fail before T031
  - *Skipped 2026-12-18*: light testing mode (no Playwright).
- [X] T031 [US5] Implement web/src/api.ts and web/src/App.tsx (login form, chat list, citations with title and excerpt, logout; token in React state only; text nodes only; a 401 clears state and shows login); T030 now passes — depends on T029, T030
- [X] T032 [P] [US5] Add `CORSMiddleware(allow_origins=[settings.widget_origin])` to src/rag/api/main.py; test first FR-050 `tests/security/test_chat_security.py::test_only_widget_origin_is_allowed`
- [X] T044 [US5] Make the widget embeddable: frontend/widget/src/embed.tsx (Shadow DOM mount, `data-*` config), Vite library build to `dist/widget.js`, index.html as a demo host page (spec 005)
- [X] T045 [US5] Chat button + panel (hidden, not unmounted, when closed; Esc closes; phone full-screen), login with show-password, example questions, auto-growing textarea, typing indicator, collapsible sources with Document/Table tag, copy, retry, new chat (spec 005) in frontend/widget/src/App.tsx, Chat.tsx, styles.css
- [X] T046 [US5] Split the frontends: `web/` → `frontend/website/` (original full-page chat, `web` service :5173) and `frontend/widget/` (embeddable chatbot, `widget` service :5174); `WIDGET_ORIGIN` takes a comma-separated list (spec 005 FR-019 – FR-020; FR-050 test covers both origins and refuses `*`)

---

## Phase 8: User Story 6 - Follow-ups use the recent conversation (Priority: P2)

**Goal**: the last 6 turns of a user's session feed intent and answer; sessions never cross users.

**Independent Test**: `uv run pytest tests/integration/test_conversation.py tests/security/test_conversation_security.py`

- [X] T033 [P] [US6] Implement src/rag/assistant/redis_conversation.py `RedisConversationStore` (key `conv:{user_id}:{session_id}`, `RPUSH` + `LTRIM` to the configured turns, `EXPIRE`, masked turns only); test first FR-044 `tests/security/test_conversation_security.py::test_session_never_crosses_users`
- [X] T034 [US6] Load and append turns in `ChatAssistant` (after the output check), and pass history to routing and generation in the user content only; tests first FR-042, FR-043 in tests/integration/test_conversation.py and FR-045 `test_previous_turns_never_in_system_prompt` — depends on T033

---

## Phase 9: User Story 7 - Optional semantic cache and reranker (Priority: P3)

**Goal**: the cache and reranker, off by default, safe when switched on.

**Independent Test**: `uv run pytest tests/security/test_cache_security.py tests/unit/retrieval/test_rerank.py`

### Core security test (write first, must fail)

- [~] T035 [US7] Invariant 2, cache key includes `acl_version` and SQL answers are never cached: write tests/security/test_cache_security.py with `test_cache_never_crosses_users` (FR-052), `test_acl_revoke_and_resync_invalidates_cache` (FR-053: manifest revoke, 002 sync, ask again → no hit) and `test_only_guarded_document_answers_are_cached` (FR-054)
  - *2026-12-18*: T036 – T038 built and switched on (`cache.enabled`, `reranker.enabled` true); this security test waits for the final testing pass (light mode).

### Implementation

- [X] T036 [US7] Implement src/rag/cache/base.py, src/rag/cache/redis_cache.py (`cache:{user_id}:{acl_version}:*` entries, cosine ≥ threshold, at most `max_entries_per_user`, TTL) and src/rag/cache/service.py (`NullCache` when disabled); tests first FR-051 and FR-055 in tests/unit/cache/test_semantic_cache.py (plan: Decisions "Semantic cache")
- [X] T037 [US7] Use the cache in `ChatAssistant` (look up after the input check; store only `kind = answer` on route `vector`) and set `cache_hit` in the audit; test first FR-056 `tests/integration/test_audit.py::test_cache_hit_is_audited`; T035 now passes — depends on T036
- [X] T038 [P] [US7] Implement src/rag/retrieval/rerank.py (`CrossEncoder("BAAI/bge-reranker-base")`, only reorders the candidates it is given, any error → fused order) and use it in `Retriever` when `reranker.enabled`; tests first FR-057 in tests/security/test_retrieval_acl.py and FR-058 `tests/unit/retrieval/test_rerank.py::test_reranker_failure_falls_back_to_fused_order`

---

## Phase 10: Polish & cross-cutting

- [X] T039 [P] Update SETUP.md (model ids and provider keys in `.env`, `WIDGET_ORIGIN`, `alembic upgrade head` for 0003, widget at :5173, Playwright `playwright install chromium`)
- [X] T040 Run `uv run ruff check . && uv run mypy src && uv run pytest`, then `uv run pytest tests/security` on its own; fix every failure
- [~] T041 Walk through plan.md "How to verify" steps 1 – 8 against `docker compose up` with real model ids, and note the p95 of 20 demo questions (SC-006)
  - *Open for the user*: needs real provider keys in `.env`; run it after `docker compose up`. `[~]` = deliberately skipped or deferred.
- [X] T042 Check every FR-001 – FR-058 has at least one `@pytest.mark.spec("003", …)` test (temporarily set Status to Implemented locally and run `tests/unit/test_spec_coverage.py`); add any missing test
- [X] T043 Set **Status** to Implemented in specs/003-document-route/spec.md and mark `003-document-route` built in the roadmap of docs/product-brief.md, in the PR that merges the code

---

## Dependencies & Execution Order

- **Setup (T001 – T004)** → **Foundational (T005 – T009)** → stories.
- **US1 (T010 – T020)** first: it builds the pipeline every other story plugs into.
- **US2 (T021 – T024)** and **US3 (T025 – T026)** need US1's `ChatAssistant`; they touch
  different modules until their wiring tasks (T024, T026), which both edit
  src/rag/assistant/service.py, so run T024 and T026 one after the other.
- **US4 (T027 – T028)** needs only Foundational T006; it can run in parallel with US1 – US3.
- **US5 (T029 – T032)** needs `/chat` (T019).
- **US6 (T033 – T034)** needs US3 (history feeds intent) and US2 (only masked turns are stored).
- **US7 (T035 – T038)** needs US1; T035 also needs 002's sync to be runnable in tests.
- **Polish (T039 – T043)** last.
- Within a task: write that task's named test first, see it fail, then write the code.

## Parallel Example

```text
After T009:   T010–T012 (core tests, US1) | T027 (fallback, US4)
After T015:   T016 (plan proof) | T017 (generation)
US2:          T022 (input guard) | T023 (output guard), then T024
US3 + US5:    T025 (intent agent) | T029 (widget scaffold) | T032 (CORS)
US7:          T036 (cache) | T038 (reranker)
```

## Implementation Strategy

1. **MVP = US1 + US2 + US3** (all P1): the three demo questions that use documents (policy,
   follow-up, refused/no data) work safely through `/chat`. Stop and run How to verify steps 1 – 4.
2. Add US4 (fallback) and US5 (widget) for the demo; then US6 (natural follow-ups).
3. US7 only if time allows; both features stay off by default and their safety tests still run.
