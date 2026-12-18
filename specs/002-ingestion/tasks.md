# Tasks: Synthetic data and ingestion (documents, chunk ACLs, tables, sync)

**Input**: `specs/002-ingestion/spec.md` (requirements, user stories) and `plan.md` (Decisions,
Data model, Interfaces, How to verify). 3-file rule: there are no other design documents.

**Tests**: Required (constitution II, TDD). Every "Write failing tests" task is done by the
`test-writer` subagent before its implementation task, tags each test
`@pytest.mark.spec("002", "FR-###")`, and the tests must fail before the code is written.

**Organization**: by user story. US2 (canary isolation) runs on generated, ingested data, so it
is scheduled after US4 (generator) and US5 (tables) even though it is P1.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: the user story from spec.md (US1–US5)

---

## Phase 1: Setup

**Purpose**: dependencies, config and package skeletons.

- [X] T001 Add `pypdf` to `[project].dependencies` and `fpdf2` to the `dev` dependency group in pyproject.toml, then `uv lock` (plan: Technical Context)
- [X] T002 [P] Add `connectors.local.manifest: _access.yaml` to configs/sources.yaml (plan: Decisions "Manifest")
- [X] T003 [P] Create empty packages src/rag/ingestion/__init__.py (docstring only), scripts/__init__.py and the tests/unit/ingestion/ folder (tests have no `__init__.py`, as elsewhere in tests/)

---

## Phase 2: Foundational (blocks every story)

**Purpose**: the `rag_ingest` role and schema, the shared embedder, ingestion settings, and the
module's types. No story can start before this phase is done.

- [X] T004 Write failing tests: add `rag_ingest` to `as_role` in tests/conftest.py; FR-065 in tests/security/test_ingest_role.py (role is NOSUPERUSER NOBYPASSRLS; cannot read `users.password_hash` or `audit_log`; a real `documents`+`chunks` insert and an `acl_version` bump succeed as `rag_ingest`; `rag_app`/`rag_reader` flags unchanged); FR-042 `test_request_roles_still_cannot_write_ingested_data` in tests/security/test_ingestion_acl.py; add `table_sources` to the RLS-forced and role-privilege parametrisations in tests/security/test_db_isolation.py
- [X] T005 Write migration src/rag/shared/db/migrations/versions/0002_ingestion.py: `rag_ingest` role, flags, `*_ingest_write` policies, column-scoped grants and EXECUTE on `app_current_user()`/`app_current_groups()`; `leave_records.note` and `leave_records.source_id` + index; `table_sources` with ENABLE+FORCE RLS, ingest-only policy, explicit REVOKE; downgrade (plan: Decisions "Writer role", Data model) — depends on T004
- [X] T006 [P] Write failing tests FR-018, FR-019 in tests/unit/shared/test_embeddings.py (real model: dimension 384 from config, same text → same vector, `max_tokens` and `token_offsets` behave)
- [X] T007 Implement src/rag/shared/embeddings.py (`Embedder` Protocol, `SentenceTransformerEmbedder`, cached `get_embedder()`, dim check against configs/rag_config.yaml) and export it from src/rag/shared/__init__.py — depends on T006
- [X] T008 [P] Write failing tests FR-066 in tests/security/test_ingest_credentials.py (`Settings` has no ingest field; fresh-subprocess import of `rag.api.main` loads no `rag.ingestion*`; `git check-ignore .env.ingest`; docker-compose.yml never names `.env.ingest`, `INGEST_DATABASE_URL`, `RAG_INGEST_PASSWORD`)
- [X] T009 Implement FR-066: add `.env.ingest` to .gitignore and create src/rag/ingestion/settings.py (`IngestSettings`, `env_file=".env.ingest"`, `ingest_database_url: SecretStr`) — depends on T008
- [X] T010 Implement src/rag/ingestion/base.py: `Connector` and `IngestionStore` Protocols, value types (`SourceFile`, `Manifest`, `DocumentEntry`, `TableEntry`, `Chunk`, `StoredDocument`, `DocumentChange`, `TableLoad`), `SkipReason`, `Issue`, `SyncReport`, `SyncRefused`, `ManifestUnusable`, `SYNC_LOCK_KEY` (plan: Interfaces)
- [X] T011 Write shared test fixtures: a fake `Embedder` (fixed-dim hash vectors, whitespace offsets) in tests/unit/ingestion/conftest.py, and a DB fixture in tests/conftest.py that builds a temporary source folder + manifest and runs `sync()` as `rag_ingest` against `owner_engine` — depends on T005, T010

**Checkpoint**: migration applies, `rag_ingest` passes FR-065/FR-042, embedder works, types exist.

---

## Phase 3: User Story 1 — Every ingested chunk carries exactly its document's access list (P1) 🎯 MVP

**Goal**: a first sync of a source folder stores every document's chunks with its manifest
access lists; anything with a missing or wrong entry is visible to no one.

**Independent Test**: `uv run pytest tests/security/test_ingestion_acl.py`

### Tests (write first, must fail)

- [X] T012 [P] [US1] Write failing tests for manifest parsing in tests/unit/ingestion/test_manifest.py: whole-manifest failures (absent, unreadable, not a mapping, wrong `version`, duplicate keys) raise `ManifestUnusable` (FR-054); one malformed entry, YAML-coerced values, missing `users`/`groups`, extra keys, bad paths (`..`, absolute, backslash) and duplicate paths are per-entry `UNREADABLE_ENTRY` (FR-028); tag FR-012/FR-028/FR-054
- [X] T013 [P] [US1] Write failing tests FR-011, FR-012 in tests/unit/ingestion/test_local_connector.py (recursive listing; manifest excluded; symlinks and paths resolving outside the root skipped; access read from the entry)
- [X] T014 [P] [US1] Write failing tests FR-013, FR-014 in tests/unit/ingestion/test_parse.py (PDF and `.txt`/`.md` to text in order; unsupported type skipped)
- [X] T015 [P] [US1] Write failing tests FR-016, FR-017 in tests/unit/ingestion/test_chunk.py (≤ effective size = `min(size, max_tokens)`; consecutive chunks of one document share the overlap; chunk text sliced exactly from the original)
- [X] T016 [P] [US1] Write failing tests FR-026, FR-027, FR-063, FR-028, FR-029 (parametrised unknown user / unknown group), FR-054, FR-056 in tests/security/test_ingestion_acl.py, plus manifest path/duplicate cases that must leave the file visible to no one
- [X] T017 [P] [US1] Write failing tests FR-020, FR-023, FR-024, FR-025 in tests/integration/test_ingestion_sync.py, plus FR-009 (sync side): a sync whose canary register path resolves inside the source root is refused without changing anything
- [X] T018 [P] [US1] Write failing test FR-059 `test_sync_report_names_every_skip_and_abort_with_reason` in tests/integration/test_ingestion_sync.py with the US1 cases: unsupported type, no text, no manifest entry, unreadable entry, unknown user, unknown group, manifest entry without file, missing source folder, unparseable manifest (each with its reason; unknown principals also name the principal)
- [X] T019 [P] [US1] Write failing test FR-041 in tests/security/test_ingestion_logging.py (captured stdout/stderr, logs and report JSON contain no document text, notes or canaries, including a forced DB error on a row whose note holds a canary)

### Implementation

- [X] T020 [US1] Implement src/rag/ingestion/manifest.py: duplicate-key-rejecting `safe_load`, stage-1 shape check, stage-2 strict pydantic entries, path normalization, duplicate-path detection (plan: Decisions "Whole vs one-entry failure", "Manifest paths") — depends on T012
- [X] T021 [P] [US1] Implement src/rag/ingestion/local_connector.py (`Connector`: recursive listing, manifest excluded, containment via `resolve()`, symlinks skipped) — depends on T013, T020
- [X] T022 [P] [US1] Implement src/rag/ingestion/parse.py (pypdf page text, UTF-8 text files, unsupported → `UNSUPPORTED_TYPE`) — depends on T014
- [X] T023 [P] [US1] Implement src/rag/ingestion/chunk.py (token windows over `embedder.token_offsets`, effective size and overlap) — depends on T015
- [X] T024 [US1] Implement src/rag/ingestion/sql_store.py part 1: engine with `hide_parameters=True, echo=False`; `lock()` with `pg_try_advisory_lock(SYNC_LOCK_KEY)` on the work connection; `current_documents`, `resolve_users`, `resolve_groups`; `write_document` (document row, chunks via `INSERT … SELECT` copying ACLs from `documents`, one `acl_version` bump for affected users, one transaction); `delete_document` with bump of previous readers — depends on T011, T016
- [X] T025 [US1] Implement src/rag/ingestion/service.py `sync()` for first ingest and fail-closed paths: abort on missing folder (FR-024) or unusable manifest (FR-054); refuse when the lock is held (FR-025); resolve the entry first, delete on missing/unreadable/unknown principal (FR-028/FR-029); parse → chunk → embed before the transaction; build `SyncReport` counts and `Issue`s (with `principal` for unknown users/groups) (FR-023, FR-059) — depends on T020–T024, T017, T018
- [X] T026 [US1] Implement src/rag/ingestion/__main__.py (`python -m rag.ingestion sync`, JSON report, exit 0/1/2, catch `BaseException` and print only the class name), `run_sync()` wiring with `IngestSettings` + YAML config only (refusing when the canary register resolves inside the source root, FR-009), logger caps for `pypdf`/`sentence_transformers`, and the public exports in src/rag/ingestion/__init__.py — depends on T025, T019

**Checkpoint**: US1 tests pass; a fixture folder ingests with correct chunk ACLs.

---

## Phase 4: User Story 3 — Deletions and access changes reach the chunks and invalidate caches (P1)

**Goal**: re-syncs apply content changes, access changes (in place) and deletions, each in one
transaction with exactly one `acl_version` increase per affected user.

**Independent Test**: `uv run pytest tests/security/test_ingestion_sync_security.py`

### Tests (write first, must fail)

- [X] T027 [P] [US3] Write failing tests FR-030, FR-057, FR-031, FR-032, FR-033, FR-034, FR-060, FR-061 (parametrised cases from the spec), FR-035, FR-040 in tests/security/test_ingestion_sync_security.py, plus: a two-connection race (membership writer holding `pg_advisory_xact_lock(SYNC_LOCK_KEY)` cannot interleave with a sync), and an "after every scenario, 0 chunks whose ACL differs from their document's" check
- [X] T028 [P] [US3] Write failing tests FR-015, FR-021, FR-022 in tests/integration/test_ingestion_sync.py (unparseable file keeps chunk text and embeddings; unchanged file not rewritten and no bump; changed content replaces all chunks), and add the FR-059 cases "unparseable file" and "failed document change (FR-035)"

### Implementation

- [X] T029 [US3] Extend src/rag/ingestion/sql_store.py: read old ACL with `SELECT … FOR UPDATE` inside each document transaction; `update_acl` rewriting `documents` and chunk ACLs in place via `UPDATE … FROM documents`; content replace (delete + insert chunks, new hash); bump old ∪ new readers once per transaction — depends on T027, T024
- [X] T030 [US3] Extend src/rag/ingestion/service.py: diff against `current_documents()` by `content_hash` and resolved ACL; unchanged → nothing; deleted files → delete; content-step failure with an access change → in-place ACL update and `CHANGE_FAILED`/`UNPARSEABLE` issue (FR-030, FR-015); per-document rollback on error (FR-035) — depends on T028, T029

**Checkpoint**: US1 and US3 tests pass; plan "How to verify" steps 6–8 work on fixtures.

---

## Phase 5: User Story 4 — Synthetic users, groups, documents, rows and canaries (P2)

**Goal**: one command creates the four users, two groups, documents, leave CSV, manifest and
canary register, idempotently and only on a synthetic dev database.

**Independent Test**: `uv run pytest tests/unit/test_gen_synthetic_data.py tests/integration/test_synthetic_data.py tests/security/test_generator_guard.py`

### Tests (write first, must fail)

- [ ] T031 [P] [US4] Write failing tests FR-003, FR-004, FR-005, FR-006, FR-007, FR-008, FR-009 (incl. a register path inside the root being refused) in tests/unit/test_gen_synthetic_data.py
- [ ] T032 [P] [US4] Write failing tests FR-001, FR-002, FR-010, FR-062 in tests/integration/test_synthetic_data.py
- [ ] T033 [P] [US4] Write failing tests FR-036 (`test_membership_change_bumps_acl_version`, exactly +1) in tests/security/test_ingestion_sync_security.py and FR-067 in tests/security/test_generator_guard.py (refuses with `DATA_MODE=real` and with a non-synthetic user present; changes nothing)

### Implementation

- [X] T034 [US4] Implement the file side of scripts/gen_synthetic_data.py: deterministic canaries, leave-policy PDF (fpdf2) for HR, one private `.md` per user with their canary, leave CSV with the owner's canary in `note`, `_access.yaml`, `data/processed/canaries.json`; refuse if the register resolves inside the root — depends on T031
- [X] T035 [US4] Implement the DB side of scripts/gen_synthetic_data.py: production guard (FR-067); upsert users (hash via `rag.access.hash_password`, password from `SYNTHETIC_USER_PASSWORD`) and groups; memberships under `pg_advisory_xact_lock(SYNC_LOCK_KEY)` with `RETURNING`-driven bumps; connects with `MIGRATION_DATABASE_URL` — depends on T032, T033, T034

**Checkpoint**: generator runs twice with identical results and no `acl_version` change.

---

## Phase 6: User Story 5 — Leave records are loaded and registered for the SQL route (P2)

**Goal**: the leave CSV loads into `leave_records` (notes included) and `leave_records` is
registered in `table_catalog` only after its owner-only RLS is verified.

**Independent Test**: `uv run pytest tests/integration/test_table_loader.py tests/security/test_table_catalog_security.py`

### Tests (write first, must fail)

- [ ] T036 [P] [US5] Write failing tests FR-043, FR-058, FR-044, FR-047, FR-064, FR-048 in tests/integration/test_table_loader.py, and add the FR-059 cases "no or unknown target table" and "unknown row owner" in tests/integration/test_ingestion_sync.py
- [ ] T037 [P] [US5] Write failing tests FR-045 (parametrised: no table named, unknown table) and FR-046 in tests/security/test_table_catalog_security.py, plus a planted `FOR ALL TO PUBLIC USING (true)` policy that must make registration refuse

### Implementation

- [X] T038 [US5] Implement src/rag/ingestion/tables.py: `PREDEFINED_TABLES` (`leave_records`, catalog columns without `source_id`), core-table deny-list, CSV row validation resolving `owner_email` without stringifying validation errors — depends on T036, T037
- [X] T039 [US5] Extend src/rag/ingestion/sql_store.py: owner-scoping check (`to_regclass`, forced RLS, `pg_attribute`, `pg_policies` with `cmd IN ('SELECT','ALL')` and `pg_has_role`); `load_table` (one transaction: delete by `source_id`, insert, upsert `table_sources` and `table_catalog`); `remove_table_source` (catalog row removed when no rows remain, counted on the ingest connection); `table_sources()` — depends on T038
- [X] T040 [US5] Extend src/rag/ingestion/service.py with the table path: unchanged by hash, load, reject (`BAD_TABLE`, `UNKNOWN_OWNER`), removed files — depends on T039

**Checkpoint**: leave records load and register; spec 004 can read `table_catalog`.

---

## Phase 7: User Story 2 — Bob never sees Alice's private content or canary (P1)

**Goal**: prove isolation on real generated and ingested data, each defence layer alone.
Depends on US1, US4 and US5.

**Independent Test**: `uv run pytest tests/security/test_canary_isolation.py`

- [ ] T041 [US2] Write tests FR-037, FR-038, FR-039 in tests/security/test_canary_isolation.py, running the generator and a sync into the test DB and checking all 12 ordered user pairs (SC-001) with RLS alone, the app ACL filter alone, and as `rag_reader`
- [ ] T042 [US2] Make T041 pass: fix any leak found in src/rag/ingestion/ or scripts/gen_synthetic_data.py (if T041 passes at once, record that here and tick)

**Checkpoint**: all five stories pass independently.

---

## Phase 8: Polish & cross-cutting

- [X] T043 [P] Document `rag_ingest`, `RAG_INGEST_PASSWORD`, `.env.ingest`, the generator and `python -m rag.ingestion sync` in SETUP.md
- [ ] T044 Run `uv run ruff check . && uv run mypy src && uv run pytest`, and `uv run pytest tests/security` standalone with `TEST_ADMIN_DATABASE_URL` set (no DB skips)
- [ ] T045 Walk through plan.md "How to verify" steps 1–9 and time SC-006 manually
- [ ] T046 Run the `security-auditor` and `spec-verifier` subagents in parallel on the branch; fix every finding before the code PR

---

## Dependencies & execution order

- **Setup (Phase 1)** → **Foundational (Phase 2)** → stories.
- **US1 (Phase 3)**: after Foundational. MVP.
- **US3 (Phase 4)**: after US1 (extends `sql_store.py` and `service.py`).
- **US4 (Phase 5)**: after Foundational; independent of US1/US3 except `SYNC_LOCK_KEY` (T010).
- **US5 (Phase 6)**: after US1 (extends the same store and service).
- **US2 (Phase 7)**: after US1, US4 and US5 (it runs on generated, ingested data).
- **Polish (Phase 8)**: after all stories.
- Within a story: tests → implementation; `manifest.py` before `local_connector.py`; store before service.

### Parallel opportunities

- Phase 1: T002, T003.
- Phase 2: T006 and T008 alongside T004/T005.
- US1: tests T012–T019 all in parallel; then T021, T022, T023 in parallel after T020.
- US4 can run alongside US1/US3 (different files) once Phase 2 is done.
- US3 and US5 both edit `sql_store.py`/`service.py`: do them one after the other.

## Parallel example: User Story 1

```text
test-writer: T012 tests/unit/ingestion/test_manifest.py
test-writer: T013 tests/unit/ingestion/test_local_connector.py
test-writer: T014 tests/unit/ingestion/test_parse.py
test-writer: T015 tests/unit/ingestion/test_chunk.py
test-writer: T016 tests/security/test_ingestion_acl.py
then: T021 local_connector.py | T022 parse.py | T023 chunk.py
```

## Implementation strategy

1. Phases 1–2, then **US1** → stop and check: chunk ACLs correct on a fixture folder (MVP).
2. **US3** → re-sync, revoke and delete work, `acl_version` exact.
3. **US4** and **US5** → real synthetic data and the leave table.
4. **US2** → canary isolation proved end to end.
5. Polish, then set spec Status to Implemented only when every box is ticked and the code merges.

## Notes

- Each test task is done by `test-writer` (writes only under `tests/`); the main session writes
  the code until those tests pass, then ticks the task.
- Never weaken a security test to make it pass; fix the code.
- Commit after each task or logical group.
