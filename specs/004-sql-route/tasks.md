---

description: "Tasks for 004-sql-route"
---

# Tasks: SQL route (validator, executor, SQL agent, both-route merging, wrong-route fallback)

**Input**: `specs/004-sql-route/spec.md`, `specs/004-sql-route/plan.md`

**Tests (light mode, user decision 2026-12-18)**: exactly two test tasks: the one security file
`tests/security/test_sql_security.py` (T006) and the one smoke test
`tests/integration/test_chat_sql_route.py` (T016). No other test tasks. While building, run only
the file you touched (`uv run pytest <file> -q`); run the full suite once, in T026.

**Organization**: by user story. Phases run US2 → US1 → US3 → US4 → US5. US2 (validator,
executor, DB revokes) needs no 003 code and US1 builds on it.

**⚠️ Blocked by 003**: tasks marked **(needs 003)** use 003's `shared/llm.py` (`ModelRouter`
with fallback, `check_model_ids`), `generation/`, `routing/` and `guardrail/`, which come from
003 tasks T006, T017, T022 – T028. Build those first. T001 – T010 can start now.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: US1 – US5 from spec.md

---

## Phase 1: Setup

- [X] T001 [P] Add the `sql:` block (`max_rows: 100`, `statement_timeout_seconds: 5`, `search_path: public`, `denied_functions`, `denied_function_patterns`) and `models.timeout_seconds.sql: 4` to configs/rag_config.yaml, exactly as in plan "Interfaces → Config"
- [X] T002 [P] Recreate the module skeleton src/rag/sql/ with a docstring-only `__init__.py` ("SQL route (spec 004): validate and run generated SQL as rag_reader") and empty `base.py`, `config.py`, `validator.py`, `executor.py`, `catalog.py`, `prompt.py`, `adk_sql.py`, `service.py`

---

## Phase 2: Foundational (blocks every story)

- [X] T003 [P] Add `CatalogTable`, `ValidQuery`, `QueryResult` (with `is_empty`: no rows or every value `None`, and `row_count`) and `DataOutcome` to src/rag/shared/types.py, and change `Citation` (`kind: Literal["document", "table"] = "document"`; `chunk_id`/`document_id` optional, default `None`), per plan "Data model → In-memory types". Export the new types from src/rag/shared/__init__.py. Fix any positional `Citation(...)` call that breaks (grep `Citation(` in src/ and tests/)
- [X] T004 Write migration src/rag/shared/db/migrations/versions/0004_sql_route.py (revision `0004`, revises `0003`) per plan "Data model → Migration":
  - a `DO` block over `pg_proc` that revokes `EXECUTE ... FROM PUBLIC` on every overload in the deny set from plan Decisions "DB-level function denial", including `lo_%`, and `dblink%` only if present;
  - `GRANT EXECUTE ON FUNCTION pg_catalog.set_config(text, text, boolean) TO rag_app`. First grep src/ and tests/ for other non-superuser roles that call `set_config`, and grant those too;
  - `audit_log` columns `sql_reject_reason`, `sql_row_count`, `fallback`, `routes_run`, with their CHECKs;
  - a `downgrade()` that reverses all of it.

  Add the four fields to `AuditRecord` and `write_audit` in src/rag/shared/audit.py. Apply it with `uv run alembic upgrade head` on the dev DB and do plan "How to verify" step 2 by hand
  - *Done 2026-12-18*: verified on scratch databases (every default denied function refused for `rag_reader`, `set_config` kept by `rag_app`). The dev DB `rag_assistant` was **not** upgraded; it is still below 0002, and teammates share it, so run `alembic upgrade head` there yourself.
- [X] T005 [P] Implement `SqlPolicy` and `load_sql_policy(rag_config_path)` in src/rag/sql/config.py (plan "Interfaces → sql/config.py"); the timeout is stored in ms

**Checkpoint**: config, types, migration and policy are ready.

---

## Phase 3: User Story 2: Generated SQL can never change data, escape the catalog or see other users' rows (P1)

**Goal**: one plain SELECT over catalog tables is the only thing that can ever run, and it runs
as `rag_reader` limited to the requesting user's rows.

**Independent Test**: `uv run pytest tests/security/test_sql_security.py -q`

- [X] T006 [US2] Write tests/security/test_sql_security.py, every test tagged `@pytest.mark.spec("004", "FR-###")`. Validator tests call `rag.sql.validate()` directly with catalog `{"leave_records"}` and the policy from configs/rag_config.yaml, and assert `QueryRejected`:
  - `test_multi_statement_is_rejected` (FR-010; parametrised: empty string, prose, `SELECT 1; SELECT 2`)
  - `test_delete_and_other_non_select_are_rejected` (FR-011; `DELETE FROM leave_records`, `UPDATE …`, `INSERT …`, `DROP TABLE leave_records`)
  - `test_data_modifying_cte_is_rejected` (FR-012; `WITH d AS (DELETE FROM leave_records RETURNING *) SELECT * FROM d`)
  - `test_off_catalog_table_is_rejected` (FR-013; `users`, `chunks`, `pg_catalog.pg_user`, `"LEAVE_RECORDS"`)
  - `test_denied_function_is_rejected` (FR-014; `pg_sleep(1)`, `pg_read_file('/etc/passwd')`, `set_config('app.user_id','x',true)`, `lo_import('/x')`, `pg_catalog.pg_sleep(1)`)
  - `test_other_users_rows_are_never_returned` (FR-021): a DB test on `rag_test` that inserts leave records with notes for Alice and Bob as owner, then runs `PgQueryRunner.run()` as Bob with hand-built `ValidQuery`s (validator bypassed): `SELECT * FROM leave_records LIMIT 100` and `SELECT * FROM leave_records WHERE user_id = '<alice id>' LIMIT 100`. Assert only Bob's rows (or none) come back and Alice's canary is in no value.

  Run it and see it fail (the module is empty)
- [X] T007 [US2] Implement `validate(sql_text, catalog_tables, policy) -> ValidQuery` and `QueryRejected(reason)` in src/rag/sql/validator.py with `sqlglot.parse(..., read="postgres")`, following plan Decisions "Statement check", "INTO and locks", "Table check", "Function check" and "Forced LIMIT" (reason codes in plan "Interfaces → sql/validator.py"). Return `root.sql(dialect="postgres")` as `ValidQuery.sql`. Then the five rejection tests in T006 pass
- [X] T008 [US2] Implement `PgQueryRunner(engine, policy).run(query, user) -> QueryResult` in src/rag/sql/executor.py, following plan Decisions "Execution recipe" (read-only → `set_config('app.user_id', :uid, true)` as `rag_app` → `SET LOCAL statement_timeout` → `SET LOCAL search_path = public, pg_temp` → `SET LOCAL ROLE rag_reader` → execute → `fetchmany(max_rows)` → always roll back) and "Timeout handling" (SQLSTATE 57014 → `QueryTimeout`; any other DB error → `QueryFailed`). Put the Protocols `QueryWriter`, `QueryRunner`, `CatalogSource` and `QueryDraft` in src/rag/sql/base.py. Then `test_other_users_rows_are_never_returned` passes
- [X] T009 [P] [US2] Implement `PgCatalogSource(engine).tables(user) -> list[CatalogTable]` in src/rag/sql/catalog.py (reads `table_catalog` as `rag_app` in `user_session`, on every call)
- [X] T010 [US2] Export `validate`, `QueryRejected`, `SqlPolicy`, `load_sql_policy`, `PgQueryRunner`, `PgCatalogSource`, `QueryTimeout`, `QueryFailed` from src/rag/sql/__init__.py. Run `uv run pytest tests/security/test_sql_security.py -q` (all green) and `uv run mypy src/rag/sql`

**Checkpoint**: invariant 4 holds at both layers without any model.

---

## Phase 4: User Story 1: Ask a question about my own data and get an answer from only my rows (P1) 🎯 MVP

**Goal**: a `sql` question gets an answer from the user's own rows, citing the table.

**Independent Test**: `uv run pytest tests/integration/test_chat_sql_route.py -q`

- [X] T011 [US1] **(needs 003)** Write `SQL_INSTRUCTION` (constant) and `build_sql_user_content(question, history, catalog)` in src/rag/sql/prompt.py, and `AdkQueryWriter(router)` (task `"sql"`, output schema `SqlDraft{sql: str}`, `tools=[]`) in src/rag/sql/adk_sql.py, following plan Decisions "Where the SQL agent sits", "Agent output format" and "Agent prompt content". Escape `<`, `>` and `&` in the question and turns. No row values anywhere (FR-002)
  - *Done 2026-12-18*: the prompt is in src/rag/sql/prompt.py. `AdkQueryWriter(client: ModelClient)` in src/rag/sql/adk_sql.py (task `sql`, `SqlDraft{sql}`, no tools via 003's `AdkBackend`) landed with 003's model router; reviewed against this task.
- [X] T012 [US1] Implement `DataRoute.run(question, user, history) -> DataOutcome` in src/rag/sql/service.py (catalog → write → validate → run; `QueryRejected` → `kind="rejected"` with the reason and raw text; empty result → `kind="empty"`; other exceptions propagate). Add `build_data_route(engine, router, rag_config)` and export both from src/rag/sql/__init__.py — depends on T007 – T011
- [X] T013 [US1] **(needs 003)** Extend the answer step in src/rag/generation/prompt.py and src/rag/generation/service.py: `answer(question, chunks, history, data: QueryResult | None = None)` adds the escaped `<rows id="T1" table=… columns=…>` block to the user content only. Label `T1` maps to a table citation (`kind="table"`, `document_title` = catalog description, `excerpt=""`), per plan Decisions "Rows into the answer prompt" and "Table citations" (FR-003, FR-004)
  - *Done 2026-12-18*: landed with 003 T017 (src/rag/generation/prompt.py `<rows id="T1">` block in the user content only; service.py maps `T1` to `kind="table"` citations with an empty excerpt). Reviewed against this task.
- [X] T014 [US1] **(needs 003)** Wire the `sql` branch into src/rag/assistant/:
  - `base.py`: add the `DataStep` Protocol and drop `not_available` from `ResponseKind`;
  - `responses.py`: new `COULDNT_FIND` text from plan Decisions; delete `NOT_AVAILABLE` and `BOTH_NOTE`;
  - `service.py`: on `sql`, set `trace.data_route_ran = True`, call `data_route.run`, answer from `kind="rows"` with the table citation always attached, and return `COULDNT_FIND` with route `sql` for `empty`/`rejected`. Then the output check runs as in 003 (FR-070);
  - cache guard: put only if `kind == "answer" and route == "vector" and not data_route_ran` (FR-050), if 003's cache call exists;
  - delete the two superseded cases `test_both_question_answers_documents_part_with_note` and `test_sql_question_gets_not_available_message` from tests/integration/test_chat_routes.py.
  - *Done 2026-12-18*: the cache guard is `_Trace.cacheable(result)` in src/rag/assistant/service.py. 003 T037 must call it before any cache `put` (no cache call exists yet).
- [X] T015 [US1] **(needs 003)** Update src/rag/api/main.py: add `"kind"` to each citation in the `/chat` response model, call `check_model_ids(["intent", "answer", "sql"])` at startup (FR-081), and build the assistant with `build_data_route(...)`
  - *Done 2026-12-18*: the citation `kind` field is in the `/chat` response. `build_chat_assistant` in src/rag/assistant/factory.py runs `check_model_ids(("intent", "answer", "sql"))` and wires `build_data_route(engine, AdkQueryWriter(router), rag_config)`, and the API builds it at startup. Reviewed, not re-run (no test runs requested).
- [X] T016 [US1] Add `FakeQueryWriter` (returns scripted SQL per question) to tests/chat_fakes.py and write the smoke test tests/integration/test_chat_sql_route.py::`test_sql_question_gets_answer_from_own_rows`: on `rag_test` with Alice's and Bob's leave records, a fake intent returning `sql`, the real validator and executor, and a fake answer model that echoes the rows it got. `/chat` as Alice gives route `sql`, a `table` citation and only Alice's totals; as Bob, only Bob's. Run only this file
  - *Done 2026-12-18*: drives `ChatAssistant` with the real `DataRoute` on `rag_test`, not HTTP `/chat`, because the production assistant can't be built before 003. The API shape is covered by tests/integration/test_chat_api.py.

**Checkpoint**: the demo question "How many leave days did I take this year?" works end to end (MVP).

---

## Phase 5: User Story 3: "No access" and "no data" look the same on the data route (P1)

**Goal**: empty, other-users-only and rejected results give one identical response, and audit
and logs never hold row values.

**Independent Test**: manual: plan "How to verify" steps 5 – 6. The rows side is covered by T006.

- [X] T017 [US3] In src/rag/assistant/service.py, make `empty` and `rejected` return byte-identical `ChatResult`s (same `COULDNT_FIND`, no citations, classified route), with no fallback after `rejected` (FR-018, FR-055)
- [X] T018 [US3] Fill the audit record in `_finish` in src/rag/assistant/service.py (FR-075): `sql_text` is the validated text, or the raw text truncated to 4,000 chars when rejected; also `sql_reject_reason`, `sql_row_count`, `routes_run`, `fallback`. Add `routes_run`, `fallback`, `sql_outcome`, `reject_reason` and `row_count` to the structlog event, and never the SQL text, rows or notes (FR-076)

---

## Phase 6: User Story 4: Questions that need both documents and my data get one answer citing both (P2)

**Goal**: `both` runs retrieval and the data route side by side and answers once, citing both.

**Independent Test**: manual: plan "How to verify" step 5 (Alice and Bob ask "Did I exceed the leave limit?").

- [X] T019 [US4] **(needs 003)** Add the `both` branch to src/rag/assistant/service.py per plan Decision "`both` concurrency": a `ThreadPoolExecutor(max_workers=2)` runs `retriever.retrieve` and `data_route.run`; set `data_route_ran`; any exception → `ChatFailed`; `rejected` counts as an empty side; both sides empty → `COULDNT_FIND` (route `both`); otherwise call `answer(question, chunks, history, data=result or None)`, and 003's "no valid citation → couldn't find" applies (FR-030 – FR-034)
- [X] T020 [US4] Remove every remaining use of the "not available" note or message in src/ (grep `NOT_AVAILABLE`, `BOTH_NOTE`, `not_available`). Keep `not_available` only in migration 0003's outcome CHECK (FR-035)

---

## Phase 7: User Story 5: A question sent down the wrong route gets one second try (P2)

**Goal**: at most one fallback, and only after an empty result with no error.

**Independent Test**: manual: plan "How to verify" step 5 ("What is the parking policy?" → audit shows `vector_to_sql`).

- [X] T021 [US5] Add the fallback to src/rag/assistant/service.py per plan Decision "Fallback rules": `vector` with zero chunks → `data_route.run` once (set `data_route_ran`); `sql` with `kind="empty"` → `retriever.retrieve` once and answer from documents; never after `rejected`, an exception, a refusal, a follow-up, a withheld answer, `both` or `unclear`; a `fallback_used` flag blocks a second hop; a fallback that finds nothing returns `COULDNT_FIND` with the **classified** route; record `fallback` and `routes_run` in the trace (FR-040 – FR-045)

---

## Phase 8: Polish & cross-cutting

- [X] T022 [P] In specs/003-document-route/spec.md, mark FR-015 and FR-016 "Superseded by 004 FR-035" (keep their numbers; replace the requirement text with that note and set their *Test* to "removed"), and update 003's User Story 3 scenarios 3 – 4 and the "Data question" edge case to point to spec 004
- [X] T023 [P] Add `sql` to the list of layer modules in tests/unit/test_module_boundaries.py so `sql/` may import only `shared` and `access` (this edits an existing check and adds no test)
- [X] T024 [P] Update SETUP.md: fill in the `sql` model id, `alembic upgrade head` for 0004, and the psql check from plan "How to verify" step 2
- [X] T025 [P] Update the `004-sql-route` row Status in docs/product-brief.md once the code is merged (⬜ → ✅ Built)
  - *Done 2026-12-18*: brief row set to \"✅ Built (manual walkthrough with real models pending)\".
- [ ] T026 Run the full gate once: `uv run ruff check . && uv run mypy src && uv run pytest`, then `uv run pytest tests/security` on its own; fix every failure. Walk through plan "How to verify" steps 1 – 6 by hand (this is where invariants 1, 2, 5 and 6 are checked)
  - *Partly done 2026-12-18*: the full gate passed (`ruff check .`, `mypy src`, `pytest`: 596 passed, 4 skipped; `pytest tests/security`: 246 passed). Still to do: the manual walkthrough of plan "How to verify" steps 4–6, which needs real model ids and 003's production assistant.

---

## Dependencies & Execution Order

- **Setup (T001, T002)** → **Foundational (T003 – T005)** → stories.
- **US2 (T006 – T010)**: needs only Foundational. It doesn't wait for 003.
- **US1 (T011 – T016)**: needs US2 and the 003 tasks listed at the top (T011, T013 – T015 are marked **needs 003**). T012 needs T007 – T011. T016 needs T012 – T015.
- **US3 (T017, T018)**: needs T014.
- **US4 (T019, T020)**: needs T014 (and 003's `Retriever`).
- **US5 (T021)**: needs T014 and T019 (same file; do it after the `both` branch to avoid conflicts).
- **Polish**: T022 – T025 any time after T014; T026 last.
- T014, T017, T018, T019 and T021 all edit src/rag/assistant/service.py, so do them in order, not in parallel.

## Parallel Opportunities

- Setup: T001 ∥ T002.
- Foundational: T003 ∥ T005 (T004 touches audit.py and the migration; also parallel-safe with T003/T005).
- US2: T009 ∥ T007/T008 (different files). T006 is written first.
- US1: T011 ∥ T013 (sql/ vs generation/), then T012, then T014, T015, T016.
- Polish: T022 ∥ T023 ∥ T024 ∥ T025.

## Parallel Example: User Story 2

```bash
Task: "Implement validate() in src/rag/sql/validator.py"            # T007
Task: "Implement PgCatalogSource in src/rag/sql/catalog.py"         # T009
# then T008 (executor) and T010 (exports + run test_sql_security.py)
```

## Implementation Strategy

1. **Now, without 003**: T001 – T010. That gives the validator, executor, DB revokes and a green
   `test_sql_security.py`, which covers the whole roadmap "Must prove" except caching.
2. **After 003's model router, generation and guardrail land**: T011 – T016 (MVP: data questions
   answered end to end, smoke test green).
3. Then T017 – T018 (no-access = no-data and audit), T019 – T020 (`both`), T021 (fallback).
4. Finish with T022 – T026 and set spec Status to Implemented only after T026 passes and every
   box is ticked.

## Notes

- Spec Status is **In Progress** (it has plan and tasks). `test_spec_coverage.py` requires
  tagged tests only for FR-010 – FR-014 and FR-021 (the ones whose test path is in
  `tests/security/`), and all of them live in `test_sql_security.py`.
- Don't run DB tests from two sessions at once (shared `rag_test`).
