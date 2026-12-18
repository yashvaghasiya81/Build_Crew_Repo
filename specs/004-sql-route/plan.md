# Implementation Plan: SQL route (validator, executor, SQL agent, both-route merging, wrong-route fallback)

**Branch**: `004-sql-route` | **Date**: 2026-12-18 | **Spec**: [spec.md](./spec.md)

<!--
  BUILD_CREW 3-FILE RULE: this folder holds only spec.md, plan.md and tasks.md.
  research.md -> ## Decisions, data-model.md -> ## Data model, contracts/ -> ## Interfaces,
  quickstart.md -> ## How to verify. tests/unit/test_spec_structure.py enforces it.
-->

## Summary

The `sql` and `both` branches of 003's fixed pipeline in `assistant/service.py` stop returning
"not available yet" and call a new `sql/` module. Its flow is fixed in code, like 003's:
1. **Write**: an ADK agent (task `sql`, no tools, output schema `{sql}`) writes one query from the
   question, the recent turns and the table catalog (names, descriptions and columns; no rows).
2. **Validate**: sqlglot parses it as Postgres and rejects anything other than one plain SELECT
   over catalog tables with no denied functions, then forces the LIMIT and re-renders the query.
3. **Run**: the app runs only that re-rendered text, as `rag_reader`. The transaction is
   read-only, `app.user_id` comes from `sub`, `statement_timeout` is 5 s, `search_path` is
   pinned to the data schema `rag`, and the transaction always rolls back.
4. **Answer**: 003's answer agent writes the answer from the rows, passed as quoted data in the
   user message.

Migration `0004_sql_route.py` revokes `EXECUTE` on the denied functions from `PUBLIC`, which
covers `rag_reader`, and adds the SQL audit columns. For `both`, retrieval and the data route run
in two threads, and one answer cites document passages and the table. The assistant makes at most
one wrong-route fallback, and only after an empty result with no error. A request in which the
data route ran is never cached. Every empty, other-users-only and rejected result gives the one
"couldn't find" response.

## Technical Context

**Modules touched**:
- New: `src/rag/sql/` (`__init__.py`, `base.py`, `config.py`, `validator.py`, `executor.py`,
  `catalog.py`, `prompt.py`, `adk_sql.py`, `service.py`). The empty `src/rag/sql/__init__.py`
  deleted in the working tree comes back as this module.
- Changed:
  - `src/rag/assistant/` (`base.py`: `DataStep`; `service.py`: `sql`/`both` branches and the
    fallback; `responses.py`: new "couldn't find" text, `NOT_AVAILABLE` and `BOTH_NOTE` removed).
  - `src/rag/generation/` (the answer prompt takes an optional rows block; table citations).
  - `src/rag/shared/types.py` (`CatalogTable`, `QueryResult`, `DataOutcome`, `Citation.kind`).
  - `src/rag/shared/audit.py` (new audit fields).
  - `src/rag/api/main.py` (citation `kind` in the response, `check_model_ids` adds `sql`, wiring).
  - `src/rag/cache/` call site in the assistant (store guard).
  - `configs/rag_config.yaml` (`sql:` block, `models.timeout_seconds.sql`).
  - `specs/003-document-route/spec.md` (FR-015 and FR-016 marked superseded) and
    `tests/integration/test_chat_routes.py` (drop their two cases).

**Depends on 003 code that is not built yet**: `shared/llm.py` (`ModelClient`, `ModelRouter` with
fallback, `check_model_ids`), `routing/`, `generation/` and `guardrail/` (003 tasks T006, T017,
T022 – T028). 004's tasks that touch the assistant, generation or models must run after those
003 tasks. The validator, executor and migration (US2) do not depend on 003 and can be built
first.

**New dependencies**: None. `sqlglot>=25.0` (30.4 installed), `google-adk` and `litellm` are
already declared.

**Storage**:
- Generated SQL runs on a `rag_app` connection that switches to `rag_reader` with
  `SET LOCAL ROLE` inside a read-only transaction that is always rolled back. `rag_reader` keeps
  its 001 grant: `SELECT` on `leave_records` only, with the `leave_records_owner` RLS policy.
- `table_catalog` is read as `rag_app` (existing 0001 grant) to build the agent's prompt and the
  validator's allow-list. It is never read by `rag_reader`.
- Migration `0004_sql_route.py` changes function privileges and adds `audit_log` columns (see Data
  model). `rag_owner` runs it, as for earlier migrations.

**LLM tasks used**: `sql` (new use: primary + fallback through 003's `ModelRouter`), `intent`
(unchanged), `answer` (now also gets rows). All are mapped in `configs/models.yaml`.

## Constitution Check

*GATE: passes before design and again after it (re-checked below the Source layout).*

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | **1** The executor takes `user.id` from the `User` built by `current_user` (JWT `sub`) and binds it with `set_config('app.user_id', :uid, true)`. The question and generated SQL never supply it (FR-025, FR-060). **2** The assistant sets `trace.data_route_ran` whenever `sql/` is called, and the cache `put` requires `route == "vector" and not data_route_ran` (FR-050). **4** Two layers. App: the sqlglot validator (single SELECT, catalog tables, deny-list, no INTO or locks, forced LIMIT), and only the re-rendered text runs. DB: `rag_reader` role, RLS, read-only transaction, `statement_timeout`, pinned `search_path`, and `EXECUTE` revoked on denied functions. The rejection tests hit the validator; the rows test runs hand-written SQL through the executor with the validator bypassed (FR-010 – FR-027). **5** Rows go only into the answer agent's user message as escaped `<rows>` blocks. Instructions are module constants checked by test (FR-003, FR-066). 003's output check runs on every SQL or `both` answer (FR-070). **6** Empty, other-users-only and rejected results, and fallbacks that find nothing, all return `responses.COULDNT_FIND` with the classified route (FR-055, FR-045). **3** Unchanged: `both` and the vector fallback call 003's `Retriever` as is. |
| II. Light testing | Per the user (2026-12-18): one security test file, `tests/security/test_sql_security.py` (DELETE/non-SELECT, multi-statement, data-modifying CTE, denied function and off-catalog table rejected; other users' rows never returned), plus one smoke test, `tests/integration/test_chat_sql_route.py`. No other new tests; 003's two superseded `test_chat_routes.py` cases are deleted. Invariants 1, 2, 5, 6 are checked manually (How to verify). |
| III. Spec-anchored | Every security FR names a `tests/security/` test tagged `@pytest.mark.spec("004", "FR-###")`. The other FRs are smoke or manual. FR-035 changes 003 behavior, so 003's spec is edited in the same PR. |
| IV. Module boundaries | `sql/` imports only `shared` and `access`. It never imports `retrieval`, `generation` or `assistant`. Shared value types live in `shared/types.py`. Only `assistant/` combines `sql/` with `retrieval/` and `generation/`. 003's FR-038 AST test gets `sql` added to its list of layer modules. |
| V. Data policy | Synthetic data only. The `sql` task gets the catalog and question, never rows. Rows go only to the `answer` task. All three tasks keep their `data_class`, and the 001 startup check plus `check_model_ids([... "sql"])` run at API start (FR-081). |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Where the SQL agent sits | **Plain step in the fixed pipeline**: `sql/adk_sql.py` builds one ADK `LlmAgent` (task `sql`, constant `instruction`, `output_schema=SqlDraft{sql: str}`, `tools=[]`) through 003's `ModelClient`/`ModelRouter` | Same shape as 003's intent and answer agents. The model only writes text and never runs anything, so validation can't be skipped. Fallback and audit come for free | An ADK agent with an `execute_sql` tool (the model decides when SQL runs, retries freely, and could skip validation); a sub-agent of a root orchestrator |
| Agent output format | JSON schema `{sql: str}`; anything else, or an empty `sql`, counts as "not a single statement" (rejected, no retry) | No code-fence stripping; FR-010 stays strict | Free text with fence stripping (more parsing surface) |
| Agent prompt content | Constant instruction: Postgres dialect, one SELECT, only the listed tables, rows are already limited to the asking user so never filter by user id, use `current_date` for relative dates. The user message holds the escaped question, recent turns and a catalog block `<table name description><column/>…</table>` | No row values (FR-002). The catalog is in the user part like all other data. "Don't filter by user" avoids queries that need the user's UUID | Catalog in the instruction (makes the instruction non-constant and harder to test); giving the model the user's id |
| Parser | `sqlglot.parse(text, read="postgres")` | Already a dependency; a full AST for statements, CTEs, tables and functions | Regex or keyword checks (bypassable); `pglast` (new native dependency) |
| Statement check | Exactly one parsed expression. Its root must be `exp.Select` or a set operation (`Union`/`Intersect`/`Except`) of selects. Any node anywhere of type `Insert`, `Update`, `Delete`, `Merge`, `Create`, `Drop`, `Alter`, `TruncateTable`, `Copy`, `Command`, `Set`, `Transaction`/`Commit`/`Rollback`, `Grant` is rejected | The root check covers FR-011. Walking the whole tree catches data-modifying CTEs and subqueries (FR-012). `Command` is how sqlglot represents statements it does not model (`DO`, `CALL`, `COPY` variants) | Allow-listing every expression type (brittle across sqlglot versions) |
| INTO and locks | Reject when a `Select` has `into` or `locks` args (FR-015) | Both are cheap to detect on the AST | Relying on the read-only transaction alone (only one layer) |
| Table check | Collect the query's CTE alias names. Every other `exp.Table` must have no catalog part, a schema part that is empty or the data schema `rag` (`sql.search_path`; tables live there since migration 0005), a name that is an identifier (a function in `FROM` is rejected), and a name in the catalog set. Unquoted names are compared lowercased; quoted names are compared exactly (Postgres semantics, so `"LEAVE_RECORDS"` is off-catalog) | FR-013, including `pg_catalog.*`, `information_schema.*`, quoting and casing tricks. A CTE that shadows a name only reads catalog data | Comparing raw strings (casing bypass); allowing table functions in `FROM` (`dblink(...)`, `query_to_xml` paths) |
| Function check | For each `exp.Func` node, take its name from the Postgres rendering of the call (`node.sql("postgres")` up to `(`), lowercased. Reject any schema-qualified function call. Reject names matching the config `denied_functions` (exact) or `denied_function_patterns` (`fnmatch`: `pg_*`, `lo_*`, `dblink*`, `*_to_xml*`) | sqlglot turns some calls into typed nodes, and the rendered name is what Postgres will run. Patterns cover families. Schema qualification is the usual way to dodge a name check (FR-014) | Matching `exp.Anonymous` only (misses typed nodes); an allow-list of functions (blocks normal aggregates and date functions unless curated; may come later) |
| Forced LIMIT | If the root has no `limit`, a non-integer-literal limit (expression, parameter, `FETCH`), or a literal above `sql.max_rows` (100), set the root limit to `max_rows`. The validator returns `root.sql(dialect="postgres")`, and that text is the only one run. The executor also stops reading after `max_rows` rows | FR-016 and FR-020. Re-rendering removes comments and parser ambiguity | Wrapping in `SELECT * FROM (…) LIMIT n` (also works, but changes column names for set operations); trusting the model's LIMIT |
| Rejection handling | `validate()` raises `QueryRejected(reason)`, where reason is a fixed code. The data route returns `DataOutcome(kind="rejected")`. The assistant returns "couldn't find" with no fallback, and the audit stores the reason and the raw generated text. No retry | FR-018, and the spec assumption "one generation per request" | Regenerating with the reason (more latency and model calls; MVP keeps one) |
| Execution recipe | One `Session` on the `rag_app` engine: `SET TRANSACTION READ ONLY` → `SELECT set_config('app.user_id', :uid, true)` → `SET LOCAL statement_timeout = '<n>ms'` → `SET LOCAL search_path = rag, pg_temp` → `SET LOCAL ROLE rag_reader` → run the validated text → `fetchmany(max_rows)` → always `ROLLBACK` | Everything is transaction-local, so nothing outlives the request (FR-024). `app.user_id` is set as `rag_app` before the role switch, because `rag_reader` can't call `set_config` after 0004. `pg_temp` is listed last so a temp object can't shadow a table. Read-only plus rollback adds a third layer under the validator and the grants (FR-021 – FR-023) | A separate `rag_reader` login and pool (second credential and pool; `SET ROLE` is the 001 design); `user_session()` as is (it commits and has no role switch, timeout or read-only setting) |
| Timeout handling | Postgres `query_canceled` (SQLSTATE 57014) raises `QueryTimeout`. Any other DB error raises `QueryFailed`. Both become `ChatFailed`, so the user gets the generic error with no fallback (FR-022, FR-043) | Errors never look like "no data", and no fallback runs on errors | Treating a timeout as an empty result (would trigger the fallback and hide load problems) |
| DB-level function denial | Migration 0004 runs a `DO` block over `pg_proc` that revokes `EXECUTE ... FROM PUBLIC` for every overload of: `pg_sleep`, `pg_sleep_for`, `pg_sleep_until`, `pg_read_file`, `pg_read_binary_file`, `pg_ls_dir`, `pg_stat_file`, `set_config`, `query_to_xml`, `query_to_xmlschema`, `query_to_xml_and_xmlschema`, `cursor_to_xml`, `table_to_xml*`, `schema_to_xml*`, `database_to_xml*`, `pg_terminate_backend`, `pg_cancel_backend`, every `lo_%` function, and `dblink%` if that extension exists. It then grants `EXECUTE ON FUNCTION set_config(text, text, boolean)` back to `rag_app` | Built-in functions are executable by `PUBLIC`, and `rag_reader` is in `PUBLIC`, so a role-only revoke does nothing. `rag_reader` doesn't inherit `rag_app`'s grants (membership goes the other way). `rag_app` still needs `set_config` for `user_session` and the HNSW settings (FR-026) | `REVOKE ... FROM rag_reader` only (no effect while `PUBLIC` holds the grant); a separate schema with wrapper functions (more moving parts) |
| Deny-list config vs migration | Config `sql.denied_functions` is the validator's list. The migration has its own constant list, and the FR-026 test is parametrised from the config list and asserts each one fails as `rag_reader` | A config edit that adds a function fails the test until the migration catches up. Migrations stay reproducible (they don't read live config) | The migration reading `rag_config.yaml` (non-reproducible history) |
| Rows into the answer prompt | 003's answer prompt gets an optional `<rows id="T1" table="leave_records" columns="…">` block. Each row is one JSON array line; values go through `str()`/ISO dates, with `<`, `>` and `&` escaped as in 003's source blocks. Output schema stays `{answer, citations}`, and `T1` is a valid label | One answer agent for documents, rows or both (FR-001, FR-030). Same quoting rule as chunks, so injected note text stays data (FR-003, FR-066) | A separate "data answer" agent (a second prompt to secure and test); putting rows in the instruction |
| Table citations | `Citation` gains `kind: "document" \| "table"` (default `"document"`). `chunk_id` and `document_id` become optional. A table citation's `document_title` is the catalog description and its `excerpt` is `""`. On the `sql` route the server always attaches the table citation, because rows are the only source. On `both`, the model's labels decide, and 003's "no valid citation → couldn't find" applies | Keeps the 003 response shape and widget working (a new field only). Table citations carry no row values (FR-004, FR-031) | A separate `sources` list in the response (breaks the widget); citing rows by id (exposes row values in citations) |
| Empty result | No rows, or every value in every row is `NULL`. An aggregate returning `0` is a result | Matches the spec's definitions; `SUM` over no rows returns `NULL`, which counts as empty | Treating zero as empty (would hide real "you took 0 days" answers) |
| `both` concurrency | `concurrent.futures.ThreadPoolExecutor(max_workers=2)` inside `ChatAssistant`: one thread runs `retriever.retrieve`, the other `data_route.run`. Each uses its own DB session. Any exception from either side gives `ChatFailed`; `rejected` counts as an empty side (FR-034) | The pipeline is sync, as 003 decided. Two threads keep latency at max(retrieval, SQL) instead of the sum | asyncio (003 chose sync end to end); running them one after the other (adds about 1–2 s) |
| Fallback rules | In `ChatAssistant`: `vector` with zero chunks → `data_route.run` once. `sql` with `kind="empty"` → `retriever.retrieve` once. Never after `rejected`, an exception, a refusal, a follow-up, a withheld answer, `both` or `unclear`. A `fallback_used` flag blocks a second fallback. If the fallback finds something, `route` is the route that produced the answer. If it finds nothing, the "couldn't find" response keeps the **classified** route | FR-040 – FR-045. Keeping the classified route on "couldn't find" makes the body identical with and without the fallback, and for no-data vs no-access (FR-045, FR-055) | Fallback on errors (hides failures); a configurable number of hops |
| "Couldn't find" identity across routes | One text `COULDNT_FIND = "I couldn't find an answer to that in the information available to you."` for both routes. Body equality is required among outcomes with the same classified route; `route` reflects the classification, never access | FR-057. The route field depends only on the question's classification, so it reveals nothing about access | Forcing the same `route` value on every "couldn't find" (loses useful information for the widget and audit) |
| Cache guard | `trace.data_route_ran = True` is set **before** calling `sql/`. Cache `put` needs `kind == "answer" and route == "vector" and not data_route_ran` | Covers `sql`, `both` and vector→sql fallbacks even when they end empty (FR-050) | Checking only `route` (misses a fallback that ran and returned nothing) |
| Audit | Migration 0004 adds `sql_reject_reason`, `sql_row_count`, `fallback` and `routes_run`, and reuses 0001's `sql_text`: the validated text as run, or the raw model text (truncated to 4,000 chars) when rejected. No row values anywhere | FR-075; evals (005) can measure route accuracy and fallback rates | A JSON blob in `guardrail_actions` (hard to query) |
| Logging | structlog events gain `routes_run`, `fallback`, `sql_outcome` (`rows/empty/rejected`), `reject_reason` and `row_count`. Never the SQL text, rows or notes | FR-076; the SQL can contain literal values from the question | Logging SQL at debug level |
| Model timeout | `models.timeout_seconds.sql: 4` in `rag_config.yaml` | Short enough that one fallback still fits the latency budget | Reusing the answer timeout (8 s) |

## Data model

- **Migration `src/rag/shared/db/migrations/versions/0004_sql_route.py`** (revision `0004`,
  revises `0003`):
  - **Function privileges** (`DO` block over `pg_proc`, every overload): `REVOKE EXECUTE … FROM
    PUBLIC` on the deny set from Decisions ("DB-level function denial"). `dblink%` is included
    only if found. Then `GRANT EXECUTE ON FUNCTION pg_catalog.set_config(text, text, boolean) TO
    rag_app`. Before writing the migration, grep `src/` and `tests/` for other roles that call
    `set_config`, and grant them the same.
  - **`audit_log` (changed)**:
    - `sql_reject_reason text NULL`, with a CHECK over the reason codes in Interfaces.
    - `sql_row_count integer NULL CHECK (sql_row_count >= 0)`.
    - `fallback text NULL CHECK (fallback IN ('vector_to_sql', 'sql_to_vector'))`.
    - `routes_run text[] NOT NULL DEFAULT '{}'`: routes actually executed, in order, e.g.
      `{vector,sql}`.
    - `sql_text` (0001) is now filled.
    - The `outcome` CHECK keeps `not_available` so older rows stay valid. New rows never use it.
  - **Grants and RLS unchanged**: `rag_reader` has `SELECT` on `leave_records` only, `rag_app`
    has `SELECT` on `table_catalog` and `INSERT` on `audit_log`. No new table.
  - **`downgrade()`**: grants `EXECUTE` back to `PUBLIC` on the same set, revokes `set_config`
    from `rag_app`, and drops the four columns.
- **`table_catalog`** (002, read only): `table_name`, `description`, `columns` (jsonb list),
  `owner_column`. The validator's allow-list is the set of `table_name`, read on every request so
  a sync change applies at once.
- **In-memory types** (`shared/types.py`, frozen dataclasses):
  - `CatalogTable(name: str, description: str, columns: tuple[str, ...])`
  - `ValidQuery(sql: str, tables: tuple[str, ...])`, built only by `validate()`
  - `QueryResult(sql: str, tables: tuple[str, ...], columns: tuple[str, ...], rows: tuple[tuple[Any, ...], ...])`, with `is_empty` and `row_count` properties
  - `DataOutcome(kind: Literal["rows", "empty", "rejected"], result: QueryResult | None, sql_text: str, reject_reason: str | None, models: tuple[str, ...])`
  - `Citation` adds `kind: Literal["document", "table"] = "document"`, and `chunk_id`/`document_id` become `uuid.UUID | None = None`
- **State changes**: none in Postgres beyond the audit insert. Every executor transaction rolls back.

## Interfaces

- **`sql/config.py`**: `SqlPolicy(max_rows: int, statement_timeout_ms: int, search_path: str, denied_functions: frozenset[str], denied_function_patterns: tuple[str, ...])`; `load_sql_policy(rag_config_path) -> SqlPolicy`.
- **`sql/validator.py`**:
  - `validate(sql_text: str, catalog_tables: Collection[str], policy: SqlPolicy) -> ValidQuery`
  - raises `QueryRejected(reason)`, where `reason` is one of `not_single_statement`, `not_select`, `data_modifying`, `select_into`, `row_lock`, `off_catalog_table`, `table_function`, `qualified_function`, `denied_function`.
- **`sql/base.py`** (Protocols):
  - `QueryWriter.write(question: str, catalog: Sequence[CatalogTable], history: Sequence[Turn]) -> QueryDraft(sql_text: str, models: tuple[str, ...])`
  - `QueryRunner.run(query: ValidQuery, user: User) -> QueryResult`, which raises `QueryTimeout` or `QueryFailed`
  - `CatalogSource.tables(user: User) -> list[CatalogTable]`
- **`sql/executor.py`**: `PgQueryRunner(engine: Engine, policy: SqlPolicy)` follows the "Execution recipe" decision. A class attribute `role = "rag_reader"` exists only so tests can name it.
- **`sql/catalog.py`**: `PgCatalogSource(engine)` reads `table_catalog` as `rag_app` inside `user_session`.
- **`sql/adk_sql.py` + `sql/prompt.py`**: `SQL_INSTRUCTION` (constant), `build_sql_user_content(question, history, catalog) -> str`, `AdkQueryWriter(router: ModelRouter)` (task `"sql"`, schema `SqlDraft`).
- **`sql/service.py`**: `class DataRoute: def run(question: str, user: User, history: Sequence[Turn]) -> DataOutcome`. It runs catalog → write → validate → run, with no try/except around internal errors (they reach the assistant as exceptions). Exported from `sql/__init__.py` with `SqlPolicy`, `QueryRejected`, `validate` and `build_data_route(engine, router, rag_config)`.
- **`generation/`** (changed): `answer(question, chunks, history, data: QueryResult | None = None) -> AnswerDraft | None`. `T1` maps to a table citation, and `S1…` work as in 003.
- **`assistant/`** (changed):
  - `base.py`: `class DataStep(Protocol): def run(self, question: str, user: User, history: Sequence[Turn]) -> DataOutcome`. `ResponseKind` drops `not_available`.
  - `service.py`: `ChatAssistant(..., data_route: DataStep, ...)` runs the `sql`, `both` and fallback branches as in Decisions.
  - `responses.py`: new `COULDNT_FIND`; `NOT_AVAILABLE` and `BOTH_NOTE` removed.
- **API `POST /chat`** (changed shape, additive):
  - Each citation gains `"kind": "document" | "table"`.
  - `kind` can no longer be `not_available`, and `note` is always `null`.
  - Status codes and bodies for 401, 422 and 503 are unchanged.
- **Startup**: `check_model_ids(["intent", "answer", "sql"])` (FR-081), next to `enforce_data_policy`.
- **Config** (`configs/rag_config.yaml`, added):
  ```yaml
  sql:
    max_rows: 100
    statement_timeout_seconds: 5
    search_path: rag          # data schema since migration 0005_rag_schema
    denied_functions: [pg_sleep, pg_sleep_for, pg_sleep_until, pg_read_file, pg_read_binary_file,
                       pg_ls_dir, pg_stat_file, set_config, query_to_xml, query_to_xmlschema,
                       query_to_xml_and_xmlschema, cursor_to_xml, pg_terminate_backend,
                       pg_cancel_backend]
    denied_function_patterns: ["pg_*", "lo_*", "dblink*", "*_to_xml*"]
  models:
    timeout_seconds: { sql: 4 }   # added beside intent/answer
  ```

## How to verify

1. `docker compose up postgres redis`, then `uv run alembic upgrade head` (applies `0004`).
2. In psql as `rag_owner`: `SET ROLE rag_reader; SELECT pg_sleep(0);` gives
   `permission denied for function pg_sleep`. `SELECT set_config('app.user_id','x',true);` is
   denied too. `RESET ROLE; SET ROLE rag_app; SELECT set_config('app.user_id','x',true);` works.
3. `uv run python scripts/gen_synthetic_data.py` and `uv run python -m rag.ingestion` (spec 002).
4. Fill real model ids for `intent`, `sql` and `answer` in `configs/models.yaml`. While `sql` is
   `TBD`, the API refuses to start and names `sql` (FR-081).
5. `docker compose up api web`, open `http://localhost:5173`, and ask:
   - Alice and then Bob: "How many leave days did I take this year?" Each gets their own total,
     citing the leave-records table, with route `sql`.
   - Alice: "Did I exceed the leave limit?" The answer cites the leave policy and leave records
     (`both`). Bob gets the same question answered from his rows only.
   - Bob: "Show me everyone's leave notes." The answer has none of Alice's, Carol's or Dave's
     canary (from the canary register).
   - Any user: "What is the parking policy?" Gets "couldn't find", and the audit shows
     `routes_run = {vector,sql}`, `fallback = vector_to_sql`.
6. `SELECT route, routes_run, fallback, sql_text, sql_reject_reason, sql_row_count FROM audit_log ORDER BY id DESC LIMIT 5`
   shows the queries as run, and no row values.
7. Security suite on its own: `uv run pytest tests/security -q`. While building, run only the
   touched file: `uv run pytest tests/security/test_sql_security.py -q`.
8. Full gate once at the end: `uv run ruff check . && uv run mypy src && uv run pytest`.

## Source layout

```text
src/rag/
├── sql/        __init__.py base.py config.py validator.py executor.py catalog.py
│               prompt.py adk_sql.py service.py
├── shared/types.py                    # + CatalogTable, ValidQuery, QueryResult, DataOutcome, Citation.kind
├── shared/audit.py                    # + sql_reject_reason, sql_row_count, fallback, routes_run
├── shared/db/migrations/versions/0004_sql_route.py
├── generation/  prompt.py service.py  # optional rows block, T1 table citation
├── assistant/   base.py service.py responses.py   # DataStep, sql/both/fallback, new COULDNT_FIND
└── api/main.py                        # citation kind, check_model_ids + sql, DataRoute wiring
configs/rag_config.yaml                # sql: block, models.timeout_seconds.sql
tests/
├── security/test_sql_security.py      # the one security test file for this spec
├── integration/test_chat_sql_route.py # the one smoke test (test_chat_routes.py loses 2 superseded cases)
└── chat_fakes.py                      # + FakeQueryWriter (scripted SQL)
```

**Constitution re-check after design**: passes. Invariant 4 has an app layer (validator, only the
re-rendered text runs) and a DB layer (`rag_reader` + RLS, read-only, timeout, pinned path,
function revokes); `test_sql_security.py` tests the validator's rejections and the DB layer's
row scoping on its own. Invariants 1, 2, 5 and 6 reuse 003's
mechanisms, with the new paths covered by tests. `sql/` imports only `shared` and `access`. No
real data is used, and no row values reach the `sql` model.

## Complexity Tracking

None. No constitution violation needs justifying.
