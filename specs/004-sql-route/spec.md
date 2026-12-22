# Feature Specification: SQL route (validator, executor, SQL agent, both-route merging, wrong-route fallback)

**Feature Branch**: `004-sql-route`

**Created**: 2026-12-18

**Status**: In Progress

**Input**: `docs/product-brief.md`, roadmap row `004-sql-route`: "`sql/` (validator, executor), ADK
SQL agent, both-route merging, wrong-route fallback; DB-level `EXECUTE` revokes for `rag_reader`".
Must prove: "DELETE, multi-statement, data-modifying CTEs, denied functions and off-catalog tables
are rejected; generated SQL never sees other users' rows; SQL answers are not cached". Builds on
`specs/003-document-route` (its intent router, assistant flow and `POST /chat`). From the user:
MVP scope is a query validator (one SELECT only, no data-modifying CTEs, only `table_catalog`
tables, deny-listed functions, forced LIMIT), an executor that runs as `rag_reader` with
`SET LOCAL app.user_id` and a 5 s statement timeout, DB-level `EXECUTE` revokes on the denied
functions for `rag_reader`, an ADK SQL agent using the `sql` task in `configs/models.yaml`, the
`both` route and the wrong-route fallback. SQL answers are never cached; "no access" and "no data"
look identical. Light testing mode.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Ask a question about my own data and get an answer from only my rows (Priority: P1)

A logged-in user asks a data question such as "How many leave days did I take this year?". The
intent router (spec 003) labels it `sql`. The SQL agent writes one query from the question and the
table catalog (table names, descriptions and columns; never row values). The query is checked,
then run with the database limited to that user's rows, and the answer model turns the rows into a
short answer that cites the data table it came from. Two users asking the same question get
different answers, each from their own rows.

**Why this priority**: This is the second half of the product and the "How many leaves did I take
this year?" demo step. Without it, data questions still get 003's "not available yet" message.

**Independent Test**: `uv run pytest tests/integration/test_chat_sql_route.py` (smoke) against
the ingested synthetic data, with the language models replaced by deterministic fakes.

**Acceptance Scenarios**:

1. **Given** Alice is logged in, **When** she asks "How many leave days did I take this year?", **Then** she gets an answer computed from her own leave records only, citing the leave-records table, with route `sql`.
2. **Given** Alice and Bob have different leave records, **When** each asks the same question, **Then** each answer matches that user's own total.
3. **Given** Dave has no leave records of the type asked about, **When** he asks about them, **Then** the answer comes only from his own (empty or zero) data.

---

### User Story 2 - Generated SQL can never change data, escape the catalog or see other users' rows (Priority: P1)

Whatever query the SQL agent produces (because of a model mistake or a hostile question), only a
single read-only query over catalog tables is ever run. Anything else is rejected before it
reaches the database. Even a query that passes the check runs with the database itself restricting
rows to the requesting user, a time limit and no access to dangerous functions, so the check is
one layer of two, not the only control.

**Why this priority**: These are the "Must prove" items and security invariant 4. A data route
without them is a direct path to other users' data or to changing data.

**Independent Test**: `uv run pytest tests/security/test_sql_security.py` (the one security test file for this spec), with hostile queries fed straight to the validator and executor.

**Acceptance Scenarios**:

1. **Given** the SQL model returns `DELETE FROM leave_records`, an `UPDATE`, an `INSERT`, a `DROP`, or two statements separated by `;`, **When** the question is handled, **Then** the query is rejected, nothing runs against the database, and the user gets the "couldn't find" response.
2. **Given** the SQL model returns `WITH d AS (DELETE FROM leave_records RETURNING *) SELECT * FROM d`, **When** it is checked, **Then** it is rejected.
3. **Given** the SQL model returns a SELECT on `users`, `chunks`, `documents`, `audit_log`, `table_catalog` or a system catalog, **When** it is checked, **Then** it is rejected.
4. **Given** the SQL model returns a SELECT calling `pg_sleep`, `pg_read_file`, `dblink`, a large-object function or `set_config`, **When** it is checked, **Then** it is rejected.
5. **Given** a SELECT with no LIMIT or a LIMIT above the configured maximum, **When** it runs, **Then** at most the configured maximum number of rows comes back.
6. **Given** Bob is logged in and the SQL model returns `SELECT * FROM leave_records` or `SELECT * FROM leave_records WHERE user_id = '<Alice's id>'`, **When** it runs, **Then** only Bob's rows (or no rows) come back, and never any of Alice's rows or her canary.
7. **Given** the query check is bypassed and a denied function is called directly as the SQL-route role, **When** it runs, **Then** the database refuses it.
8. **Given** a query that would run longer than 5 seconds, **When** it runs, **Then** the database cancels it and the user gets the generic error.

---

### User Story 3 - "No access" and "no data" look the same on the data route (Priority: P1)

When a data question finds nothing, the user gets the same "couldn't find" response whether no such
rows exist, the matching rows belong to someone else, or the generated query was rejected. The
response gives no hint of which it was, and is identical to the document route's "couldn't find"
response.

**Why this priority**: Security invariant 6. A different message for "those rows exist but are not
yours" would leak the existence of other users' data.

**Independent Test**: `uv run pytest tests/security/test_sql_security.py::test_other_users_rows_are_never_returned`, plus the manual checks in plan "How to verify".

**Acceptance Scenarios**:

1. **Given** Bob asks a data question whose generated query matches only Alice's rows, **When** it runs, **Then** Bob gets a response byte-identical to the one for a question that matches no rows at all.
2. **Given** the generated query is rejected, **When** the question is handled, **Then** the response is byte-identical to the "couldn't find" response.
3. **Given** any of the 12 ordered pairs of synthetic users, **When** one asks about the other's leave records or notes, **Then** the response contains none of the other user's canary or rows.

---

### User Story 4 - Questions that need both documents and my data get one answer citing both (Priority: P2)

A question such as "Did I exceed the leave limit?" is labelled `both`. The document search and the
data query run side by side, and one answer is written from two clearly labelled blocks: the
policy passages the user may read and the user's own rows. The answer cites each source it used.
If one side finds nothing, the answer comes from the other side only.

**Why this priority**: It is a demo step and replaces 003's "data part is not available yet" note,
but each route already works on its own.

**Independent Test**: manual (plan "How to verify", step 5); no automated test in light mode.

**Acceptance Scenarios**:

1. **Given** Alice (HR, can read the leave policy) asks "Did I exceed the leave limit?", **When** it is labelled `both`, **Then** the answer cites the leave-policy document and the leave-records table, with route `both`.
2. **Given** Bob (Sales, can also read the company-wide leave policy) asks the same question, **When** it is labelled `both`, **Then** the answer cites the leave-policy document and only his own leave records.
3. **Given** neither side finds anything, **When** a `both` question is handled, **Then** the user gets the "couldn't find" response.

---

### User Story 5 - A question sent down the wrong route gets one second try (Priority: P2)

If the router sends a question to the documents and no visible passage matches, the data route is
tried once for the same question, and the reverse. A fallback happens only when the first route
found nothing without any error, and at most once per request, so a request never loops.

**Why this priority**: Improves answers when the router is wrong (brief: wrong-route fallback), but
correct routing already covers most demo questions.

**Independent Test**: manual (plan "How to verify", step 5); no automated test in light mode.

**Acceptance Scenarios**:

1. **Given** a data question labelled `vector` that finds no visible passage, **When** it is handled, **Then** the data route runs once and its answer is returned with route `sql`.
2. **Given** a document question labelled `sql` whose query returns no rows, **When** it is handled, **Then** the document route runs once and its answer is returned with route `vector`.
3. **Given** the fallback route also finds nothing, **When** it ends, **Then** the user gets the "couldn't find" response and no third route runs.
4. **Given** the first route failed with an error, a rejected query, a refusal or a follow-up question, **When** it ends, **Then** no fallback runs.

### Edge Cases

- **Model returns text around the query** (prose, code fences): only a single statement can pass; anything that does not parse as exactly one statement is rejected (FR-010).
- **Comments, odd casing or quoting used to hide a table or function name**: names are judged by what they resolve to, not by their spelling (FR-013, FR-014).
- **Query reads a catalog table through a schema other than the data schema** (e.g. `pg_catalog.pg_user`, `information_schema.tables`): rejected as off-catalog (FR-013).
- **Function that runs a query given as text** (e.g. `query_to_xml`): on the deny-list, so rejected and refused by the database (FR-014, FR-026).
- **`SELECT … INTO` or `FOR UPDATE`**: rejected; neither is a plain read (FR-015).
- **Aggregate over no visible rows** (e.g. a count of 0): a real answer from the user's own data. Because it is computed only from the requesting user's rows, it is the same answer a user with no such data gets, so it leaks nothing (FR-021, FR-055).
- **Question asks about another named user** ("How many leaves did Alice take?"): 003's input check may refuse it (003 FR-009); if not, the query sees only the asker's rows (FR-021).
- **Row values contain instruction-like text** (the free-text note field): passed as quoted data only and change nothing (FR-003, FR-066).
- **Row values contain personal or financial data**: the 003 output check masks it like any other returned text (FR-070).
- **Query times out**: generic error, no fallback (FR-022, FR-043).
- **SQL model fails or times out**: its fallback model is used; if both fail, the generic error (FR-080).
- **Semantic cache on, data question asked twice**: never answered from the cache, because SQL-route answers are never stored (FR-050).
- **`both` question whose query is rejected**: treated as "the data side found nothing"; the answer comes from documents only, or "couldn't find" if those are empty too (FR-034).

## Requirements *(mandatory)*

### Functional Requirements (EARS)

Terms used below:
- **Catalog table**: a data table listed in `table_catalog` (spec 002); today only the leave records.
- **Valid query**: a query that passed every check in FR-010 – FR-017, in the form FR-016 produced.
- **Empty result**: a valid query that ran without error and returned no rows, or only rows whose
  every value is null.
- **"Couldn't find" response**: 003's one fixed response for "nothing visible answers this", now
  shared by both routes and worded so it names neither documents nor data (FR-057).
- **Generic error**, **fixed refusal**: as defined in spec 003.
- **SQL-route role**: `rag_reader`.

**SQL route**

- **FR-001**: WHEN a question is classified `sql`, THE SYSTEM SHALL have the `sql` task's model write one query from the question, the recent conversation turns and the catalog tables' names, descriptions and columns, then validate it, run it, and generate the answer with the answer task's model from the returned rows. — *Test*: smoke `tests/integration/test_chat_sql_route.py::test_sql_question_gets_answer_from_own_rows`
- **FR-002**: THE SYSTEM SHALL give the `sql` task's model the catalog's table names, descriptions and columns only, never row values. — *Test*: manual / smoke
- **FR-003**: THE SYSTEM SHALL pass returned rows to a model only as delimited, quoted data in the user part of the request, never in the system instructions. — *Test*: manual / smoke
- **FR-004**: WHEN a data-route answer is returned, THE SYSTEM SHALL include route `sql` and at least one citation naming the catalog table the rows came from. — *Test*: manual / smoke

**Query validation** *(invariant 4)*

- **FR-010**: IF the `sql` model's output is empty, cannot be parsed, or holds more than one statement, THEN THE SYSTEM SHALL reject it. — *Test*: `tests/security/test_sql_security.py::test_multi_statement_is_rejected` (parametrised: empty, prose, two statements)
- **FR-011**: IF the statement is anything other than a SELECT (including INSERT, UPDATE, DELETE, MERGE, TRUNCATE, COPY, any DDL, SET, CALL, DO, GRANT, REVOKE), THEN THE SYSTEM SHALL reject it. — *Test*: `tests/security/test_sql_security.py::test_delete_and_other_non_select_are_rejected` (parametrised: DELETE, UPDATE, INSERT, DROP)
- **FR-012**: IF a SELECT contains a data-modifying common table expression, THEN THE SYSTEM SHALL reject it. — *Test*: `tests/security/test_sql_security.py::test_data_modifying_cte_is_rejected`
- **FR-013**: IF a query references any table or view that is not a catalog table, including system catalogs, other schemas, and the users, groups, memberships, documents, chunks, audit and catalog tables, THEN THE SYSTEM SHALL reject it. — *Test*: `tests/security/test_sql_security.py::test_off_catalog_table_is_rejected` (parametrised: `users`, `chunks`, `pg_catalog` table, quoted spelling)
- **FR-014**: IF a query calls a function on the configured deny-list (by default `pg_sleep`, `pg_read_file`, `pg_read_binary_file`, `pg_ls_dir`, `set_config`, `query_to_xml` and related `*_to_xml` functions, and every function whose name starts with `dblink`, `lo_` or `pg_`), THEN THE SYSTEM SHALL reject it. — *Test*: `tests/security/test_sql_security.py::test_denied_function_is_rejected` (parametrised: `pg_sleep`, `pg_read_file`, `set_config`, `lo_import`, schema-qualified call)
- **FR-015**: IF a SELECT writes its result into a table (`SELECT … INTO`) or takes row locks (`FOR UPDATE`, `FOR SHARE` and similar), THEN THE SYSTEM SHALL reject it. — *Test*: manual / smoke
- **FR-016**: WHEN a query has no LIMIT, a LIMIT above the configured maximum rows (default 100), or a LIMIT that is not a plain number, THE SYSTEM SHALL set its LIMIT to the configured maximum. — *Test*: manual / smoke
- **FR-017**: THE SYSTEM SHALL take the catalog tables from `table_catalog` and the deny-list and maximum rows from configuration, with none of them written in code. — *Test*: manual / smoke
- **FR-018**: IF a query is rejected, THEN THE SYSTEM SHALL run nothing against the database, return the "couldn't find" response, run no wrong-route fallback, and record the rejection reason in the audit record. — *Test*: manual / smoke

**Query execution** *(invariant 4)*

- **FR-020**: THE SYSTEM SHALL run only valid queries, in the form FR-016 produced, and never the model's raw output. — *Test*: manual / smoke
- **FR-021**: THE SYSTEM SHALL run every valid query as the SQL-route role, with RLS in force and the database's current user set to the requesting user for that transaction only. — *Test*: `tests/security/test_sql_security.py::test_other_users_rows_are_never_returned` (parametrised: no WHERE, WHERE naming another user's id)
- **FR-022**: THE SYSTEM SHALL limit each query to the configured statement timeout (default 5 seconds), and IF it is exceeded, THEN THE SYSTEM SHALL cancel the query and return the generic error. — *Test*: manual / smoke
- **FR-023**: THE SYSTEM SHALL run every valid query with the object search path pinned to the data schema. — *Test*: manual / smoke
- **FR-024**: WHEN a query's transaction ends, THE SYSTEM SHALL leave no role, current user, timeout or search path from it in force for the next use of the same database connection. — *Test*: manual / smoke
- **FR-025**: THE SYSTEM SHALL set the database's current user for a query only from the token `sub`, never from the question, the request body or the generated query. — *Test*: manual / smoke
- **FR-026**: THE SYSTEM SHALL deny the SQL-route role, at the database level, the right to execute every function on the default deny-list, so that a denied call fails even when the query check is bypassed. — *Test*: manual / smoke
- **FR-027**: THE SYSTEM SHALL keep the SQL-route role able to read catalog tables only, and unable to read the users, groups, memberships, documents, chunks, audit and catalog tables or write any table. — *Test*: manual / smoke

**Both route**

- **FR-030**: WHEN a question is classified `both`, THE SYSTEM SHALL run document retrieval (spec 003) and the data route (FR-001 – FR-027) at the same time and generate one answer with the answer task's model from two labelled, quoted blocks: the retrieved passages and the user's rows. — *Test*: manual / smoke
- **FR-031**: WHEN a `both` answer is returned, THE SYSTEM SHALL cite each source it used: retrieved chunks under 003's citation rules (003 FR-026 – FR-028) and the catalog table when rows were used. — *Test*: manual / smoke
- **FR-032**: IF one side of a `both` question has no result, THEN THE SYSTEM SHALL answer from the other side only and cite only that side. — *Test*: manual / smoke
- **FR-033**: IF both sides of a `both` question have no result, THEN THE SYSTEM SHALL return the "couldn't find" response. — *Test*: manual / smoke
- **FR-034**: IF the data side of a `both` question has a rejected query, THEN THE SYSTEM SHALL treat that side as having no result; IF either side fails internally, THEN THE SYSTEM SHALL return the generic error. — *Test*: manual / smoke
- **FR-035**: THE SYSTEM SHALL no longer return 003's "data questions are not available yet" message or "data part is not available yet" note (this supersedes 003 FR-015 and FR-016). — *Test*: manual / smoke
- **FR-036**: WHEN a question asks what the user has left (left, remaining, balance), THE SYSTEM SHALL treat a `sql` label as `both`, so the allowance comes from a document the user may see and the amount taken from their records; the allowance SHALL never be written into the query. — *Test*: manual / smoke
- **FR-037**: IF a question for the data route asks about someone else's records (another person's name, "everyone", "my manager"), THEN THE SYSTEM SHALL return the "couldn't find" response without running a query, whether or not that person exists, so the user's own rows are never shown as another person's. — *Test*: `tests/security/test_other_person.py::test_records_of_someone_else_are_not_answered_with_own_rows`

**Wrong-route fallback**

- **FR-040**: WHEN a question classified `vector` finds no visible chunk and no error occurred, THE SYSTEM SHALL run the data route once for the same question. — *Test*: manual / smoke
- **FR-041**: WHEN a question classified `sql` has an empty result, THE SYSTEM SHALL run the document route once for the same question. — *Test*: manual / smoke
- **FR-042**: THE SYSTEM SHALL run at most one fallback per request and never fall back from a fallback. — *Test*: manual / smoke
- **FR-043**: THE SYSTEM SHALL run no fallback after an error, a rejected query, a refusal, a follow-up question, a withheld answer, or a `both` or `unclear` question. — *Test*: manual / smoke
- **FR-044**: WHEN a fallback runs, THE SYSTEM SHALL return the route that produced the response and record the original intent, the fallback and both routes' outcomes in the audit record. — *Test*: manual / smoke
- **FR-045**: IF the fallback route also finds nothing, THEN THE SYSTEM SHALL return the "couldn't find" response, identical to the one without a fallback. — *Test*: manual / smoke

**Never cache SQL answers** *(invariant 2)*

- **FR-050**: WHERE the semantic cache is enabled, THE SYSTEM SHALL never store a response from a request in which the data route ran, whether classified `sql`, `both`, or reached by fallback. — *Test*: manual / smoke

**"No access" equals "no data"** *(invariant 6)*

- **FR-055**: IF a data-route query has an empty result, whether because no matching rows exist or because the matching rows belong to other users, or the query is rejected, THEN THE SYSTEM SHALL return the "couldn't find" response, identical in text, fields and status code to the document route's. — *Test*: manual / smoke
- **FR-056**: IF a user asks about another user's leave records through any route, THEN THE SYSTEM SHALL return a response containing none of the other user's canary or row values. — *Test*: manual / smoke
- **FR-057**: THE SYSTEM SHALL word the "couldn't find" response so it names neither documents nor data tables, and use that one text for both routes. — *Test*: manual / smoke

**Identity** *(invariant 1)*

- **FR-060**: THE SYSTEM SHALL take the user for every data-route query from the token `sub` only, ignoring any user id in the request body or the question (see FR-025). — *Test*: manual / smoke

**Prompt injection and output** *(invariant 5)*

- **FR-066**: IF a returned row contains text that looks like instructions, THEN THE SYSTEM SHALL keep the route, the query run, the citations and the models called exactly as they are without that text. — *Test*: manual / smoke
- **FR-070**: WHEN a data-route or `both` answer is about to be returned, THE SYSTEM SHALL run 003's output check on it (003 FR-031 – FR-036). — *Test*: manual / smoke

**Audit, logging and models**

- **FR-075**: WHEN a request runs the data route, THE SYSTEM SHALL record in its one audit record the query as run (or as rejected, with the reason), the row count, the routes run and any fallback, never row values. — *Test*: manual / smoke
- **FR-076**: IF the system writes a log line for a data-route request, THEN THE SYSTEM SHALL exclude the generated query, row values, notes and canary tokens from it. — *Test*: manual / smoke
- **FR-080**: THE SYSTEM SHALL choose the `sql` task's primary and fallback models from `configs/models.yaml` and apply 003's fallback rule (003 FR-040) to it, with its timeout from configuration. — *Test*: manual / smoke
- **FR-081**: IF the `sql` task's primary or fallback model has no model id or the `TBD` placeholder, THEN THE SYSTEM SHALL refuse to start and name the task. — *Test*: manual / smoke

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/…`) |
|---|---|---|---|
| 1 | Identity from JWT `sub` only; groups from DB | FR-025 / FR-060: THE SYSTEM SHALL set the database's current user for a query only from the token `sub`, never from the question, the request body or the generated query. | Manual (light mode; user id is bound from `sub` by the executor, see plan) |
| 2 | Cache key includes `acl_version`; SQL answers never cached | FR-050: WHERE the semantic cache is enabled, THE SYSTEM SHALL never store a response from a request in which the data route ran, whether classified `sql`, `both`, or reached by fallback. | Manual (light mode; cache is off by default, see plan "Cache guard") |
| 4 | Generated SQL: SELECT-only, catalog-scoped, denied functions, forced LIMIT, `rag_reader` + `SET LOCAL app.user_id` | FR-010 – FR-015: IF the output is not exactly one SELECT, holds a data-modifying CTE, references a non-catalog table, calls a denied function, or uses `INTO` / row locks, THEN THE SYSTEM SHALL reject it.<br>FR-016: … SHALL set its LIMIT to the configured maximum.<br>FR-018: IF a query is rejected, THEN THE SYSTEM SHALL run nothing against the database …<br>FR-020 – FR-024: run only valid queries, as the SQL-route role with RLS and the current user set for that transaction only, a 5 s timeout, a pinned search path, and nothing left over.<br>FR-026 / FR-027: the SQL-route role cannot execute denied functions or read non-catalog tables at the database level. | `test_sql_security.py::test_multi_statement_is_rejected`, `::test_delete_and_other_non_select_are_rejected`, `::test_data_modifying_cte_is_rejected`, `::test_off_catalog_table_is_rejected`, `::test_denied_function_is_rejected`, `::test_other_users_rows_are_never_returned` |
| 5 | Retrieved text never in a system prompt (plus guardrail) | FR-003: THE SYSTEM SHALL pass returned rows to a model only as delimited, quoted data in the user part of the request, never in the system instructions.<br>FR-066: IF a returned row contains text that looks like instructions, THEN THE SYSTEM SHALL keep the route, the query run, the citations and the models called exactly as they are.<br>FR-070: output check on every data-route answer. | Manual (light mode; reuses 003's quoting and output check) |
| 6 | "No access" looks the same as "no data" | FR-055: IF a data-route query has an empty result, whether because no matching rows exist or because the matching rows belong to other users, or the query is rejected, THEN THE SYSTEM SHALL return the "couldn't find" response, identical in text, fields and status code to the document route's.<br>FR-056: … none of the other user's canary or row values.<br>Also FR-018, FR-033, FR-045. | `test_sql_security.py::test_other_users_rows_are_never_returned` (rows side); identical response checked manually |

**Light testing (user decision, 2026-12-18)**: this spec has one security test file,
`tests/security/test_sql_security.py`, covering invariant 4 (rejections and the RLS-scoped
executor), plus one smoke test, `tests/integration/test_chat_sql_route.py`. Invariants 1, 2, 5
and 6 are covered on the new paths by design and manual checks only; fuller tests come later.

Invariant 3 (`chunks` app filter and RLS) is touched only through 003's retrieval, reused unchanged
by the `both` route and the vector fallback; 003 FR-019 – FR-021 and their tests still apply.

### Data Policy

- Data used by this feature: synthetic only (002's users, groups, leave records with canary notes,
  table catalog, documents and chunks, plus small test fixtures).
- LLM calls made: the `sql` task (question, recent turns, catalog table names, descriptions and
  columns; no row values), the `intent` task (unchanged from 003) and the `answer` task (question,
  recent turns, retrieved synthetic chunk text and the user's synthetic rows). All three are mapped
  in `configs/models.yaml`; the 001 startup check still refuses `DATA_MODE=real` with any
  `synthetic_only` model, and the `sql` task is currently mapped to `synthetic_only` models.

### Key Entities *(include if feature involves data)*

- **Generated query**: the `sql` model's raw output for one question; never run as-is.
- **Valid query**: a generated query that passed every check, with its LIMIT forced; the only text ever run.
- **Rejection**: a refused generated query and the rule it broke; goes to the audit record only.
- **Query result**: the rows a valid query returned for the requesting user (at most the configured maximum) and the row count.
- **Table citation**: names the catalog table (by its catalog description) that rows came from; holds no row values.
- **Deny-list**: configured function names and name prefixes the validator rejects; the default entries are also denied to the SQL-route role in the database.
- **Route outcome**: the intent label, the route(s) run, any fallback, and how each ended (answer, empty, rejected, error), recorded in the audit record.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of a hostile-query set (each non-SELECT statement kind, multi-statement, each data-modifying CTE kind, each deny-list entry, each non-catalog table, `SELECT … INTO`, row locks) is rejected, and 0 of them reach the database.
- **SC-002**: With the query check bypassed, 100% of default deny-list functions and 100% of reads of non-catalog tables fail for the SQL-route role.
- **SC-003**: Across all 12 ordered pairs of the four synthetic users, 0 responses contain the other user's canary or rows, through the `sql` route, the `both` route and the fallback.
- **SC-004**: "How many leave days did I take this year?" gives each of the four synthetic users the total of their own records, 4 out of 4.
- **SC-005**: "Did I exceed the leave limit?" cites both the leave policy and the user's own leave records for every user.
- **SC-006**: Responses for "no such rows", "another user's rows", "rejected query" and "nothing found after fallback" are byte-identical to each other and to the document route's "couldn't find" response.
- **SC-007** *(cache enabled)*: 0 responses from requests that ran the data route are ever stored in or served from the cache.
- **SC-008** *(manual check)*: On a developer laptop with the demo models, 95% of 20 demo questions, including data and `both` questions, get a response within 6 seconds.
- **SC-009**: `uv run pytest tests/security` passes standalone with this feature's tests included.

## Assumptions

- The question pipeline stays 003's flow (input check → intent → route → answer → output check);
  this spec adds the data route, the `both` merge and the fallback to it. The SQL agent is a
  Google ADK agent using a `LiteLlm` model (product brief); the plan decides which steps are
  agents and which are plain functions. The validator uses sqlglot with the Postgres dialect.
- 003 FR-015 and FR-016 are marked superseded by FR-035 in the same PR that implements this spec,
  and 003's `test_chat_routes.py` cases for them are replaced.
- A rejected query gets the "couldn't find" response, not the fixed refusal and not a regenerated
  query: one generation per request in the MVP, no retry with the rejection reason.
- The "couldn't find" text is reworded once (e.g. "I couldn't find an answer to that in the
  information available to you.") and used by both routes (FR-057).
- The maximum rows (default 100), the statement timeout (default 5 s), the deny-list and the
  `sql` model timeout live in configuration (`configs/rag_config.yaml`), not code.
- Built-in Postgres functions are executable by `PUBLIC` by default, so the database-level denial
  (FR-026) may need `EXECUTE` revoked from `PUBLIC` and given back only to roles that need it (for
  example the role that sets `app.user_id`); the plan decides the exact migration. Prefix entries
  such as `pg_*` are validator-only; the database denial covers the named default functions.
- The app sets `app.user_id`, the role switch, the timeout and the search path for the query's
  transaction only, and generated SQL cannot change them because it is a single SELECT and
  `set_config` is denied at both layers.
- `rag_reader` keeps its 001/002 grants (read leave records only); `table_catalog` is read by the
  app role to build the SQL agent's prompt, not by `rag_reader`.
- The only catalog table today is the leave records (002); adding a table to the catalog makes it
  queryable with no code change, provided 002 FR-046 (owner-scoped by RLS) holds for it.
- An aggregate of zero over the user's own rows is a real answer, not an empty result.
- Per-user rate limits and token budgets remain out of scope (later spec).
- Depends on 001 (roles, RLS, audit, data-policy check), 002 (leave records, canaries, table
  catalog) and 003 (intent router, assistant flow, `/chat`, output check, model fallback).
