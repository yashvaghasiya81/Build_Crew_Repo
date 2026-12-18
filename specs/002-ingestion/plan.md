# Implementation Plan: Synthetic data and ingestion (documents, chunk ACLs, tables, sync)

**Branch**: `002-ingestion` | **Date**: 2026-12-17 | **Spec**: [spec.md](./spec.md)

## Summary

A generator script creates four synthetic users, two groups, documents, a leave-records CSV, an
access manifest and a canary register. A new `ingestion/` module syncs the local source folder
into Postgres: it parses PDF/text, chunks by embedding-model tokens, embeds with the shared
`bge-small` embedder, and copies each document's manifest access lists onto every chunk. Each
document change (add, content, access, delete) is one transaction that also bumps the
`acl_version` of every affected user, so a change and its bump are never seen apart. Leave
records load into the existing RLS-protected table and are registered in `table_catalog`.
Ingestion writes as a new least-privilege `rag_ingest` role (not a superuser, RLS applies),
whose URL lives only in the ingestion process; the request roles stay read-only.

## Technical Context

**Modules touched**: `src/rag/ingestion/` (new, incl. its own `settings.py`),
`src/rag/shared/embeddings.py` (new), `src/rag/shared/db/migrations/versions/0002_ingestion.py`
(new), `scripts/gen_synthetic_data.py` (new, with `scripts/__init__.py` so tests can import it),
`tests/conftest.py` (add `rag_ingest` to `as_role`). `rag.shared.Settings` is **not** changed.

**New dependencies**: `pypdf` (runtime: PDF text extraction, pure Python); `fpdf2` (dev group:
the generator writes the leave-policy PDF; not needed at runtime).
`sentence-transformers` is already a dependency.

**Storage**: `documents`, `chunks`, `users.acl_version`, `user_groups` (generator only),
`leave_records` (+2 columns), `table_catalog`, new `table_sources`. Roles: new `rag_ingest`
(NOSUPERUSER NOBYPASSRLS, column-scoped grants, own write policies) for sync; the owner/superuser
`rag_owner` only for migrations and the dev-only generator; `rag_app` and `rag_reader` unchanged
and read-only.

**LLM tasks used**: None.

## Constitution Check

*GATE: must pass before tasks. Re-checked after the design sections below: pass.*

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | **#1** chunks store group ids, never expanded members (`sql_store.write_document`); membership resolved by `app_current_groups()` at query time (DB). **#2** every document transaction locks the document row, reads its old ACL, and ends with one `UPDATE users SET acl_version = acl_version + 1` for the affected set, in the same transaction; membership writers share the sync's advisory lock so no member is missed (app), and the cache key (spec 003) reads that column. **#3** chunk ACL arrays are copied in SQL from their `documents` row (app) and the existing `chunks_acl` RLS policy applies — also to the writer, which is not a superuser (DB); FR-037/FR-038 test each layer alone. **#4** catalog entries come only from a code registry of predefined tables, and registration verifies in `pg_policies` that the only SELECT policy reaching `rag_reader` is `<owner_column> = app_current_user()` (app + DB); `rag_reader` grants unchanged. **DB roles** ingestion runs as `rag_ingest` (NOSUPERUSER NOBYPASSRLS, no read of `password_hash`/`audit_log`); its URL never enters `rag.shared.Settings` or the API/worker env (FR-065, FR-066). **#5** not touched (no LLM calls). **#6** deleted and forbidden chunks are both simply absent under RLS; no error path distinguishes them. |
| II. Test-first | Each FR's named test (spec) is written red by `test-writer` before its implementation file: `test_manifest.py` → `manifest.py`, `test_local_connector.py` → `local_connector.py`, `test_parse.py` → `parse.py`, `test_chunk.py` → `chunk.py`, `test_embeddings.py` → `embeddings.py`, `tests/security/test_ingestion_*.py` + `tests/integration/test_ingestion_sync.py` → `sql_store.py`/`service.py`, `test_table_loader.py` + `test_table_catalog_security.py` → `tables.py`, `test_gen_synthetic_data.py` + `test_synthetic_data.py` → `scripts/gen_synthetic_data.py`. |
| III. Spec-anchored | All live FRs (FR-001 – FR-048, FR-054, FR-056 – FR-067) map to a test → implementation task pair in `tasks.md`. Spec assumptions updated in this PR for the two extra migration items (see Data model). |
| IV. Module boundaries | `ingestion/__init__.py` exports `sync`, `SyncReport`, `SkipReason`, `SyncRefused`; Protocols in `ingestion/base.py`; entry in `ingestion/service.py`. Ingestion imports only `rag.shared` (embedder, settings, logging, db) — never `access/` internals. The generator imports `rag.access.hash_password` via `rag.access`'s public API. |
| V. Data policy | Synthetic data only. No LLM. Embeddings run locally (`BAAI/bge-small-en-v1.5`, from `configs/rag_config.yaml`); no text leaves the machine. |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Writer role | New `rag_ingest` role (0002): `LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT`, password from `RAG_INGEST_PASSWORD` on first create (as 0001 does); policies `<t>_ingest_write FOR ALL TO rag_ingest` on `documents`, `chunks`, `leave_records`, `table_sources`; grants `SELECT, INSERT, UPDATE, DELETE` on those plus `table_catalog`, `SELECT (id, email, acl_version)` and `UPDATE (acl_version)` on `users` (the bump reads the column), `SELECT` on `groups`, `user_groups`, and `EXECUTE` on `app_current_user()`, `app_current_groups()` (the existing SELECT policies have no `TO` clause, so Postgres evaluates them for `rag_ingest` too; with `app.user_id` unset both return nothing) | `rag_owner` is the cluster superuser (compose, `SETUP.md`): it skips RLS even with FORCE and can alter roles, and the sync process parses untrusted PDFs. A non-superuser writer keeps RLS and grants meaningful (audit F1) | Owner/superuser URL: RLS bypassed, full-DB blast radius from a parser bug |
| Where the ingest URL lives | `IngestSettings` in `rag/ingestion/settings.py` reads `INGEST_DATABASE_URL` from the process env or a git-ignored `.env.ingest` that no compose service references; `rag.shared.Settings` gets no new field; `rag.api` never imports `rag.ingestion` | The API and worker load `.env`; a field there would put the writer DSN in every request-serving process (audit F2) | A field on the shared `Settings` "that the API never reads": convention only, not enforced |
| Generator's DB access | `MIGRATION_DATABASE_URL` (owner), dev-only; it writes `users.password_hash`, which `rag_ingest` must not touch | Seeding users is a setup step like migrations, not part of sync | Giving `rag_ingest` write on `users`: widens the sync role for a dev tool |
| Generator production guard | Refuse to run unless `DATA_MODE=synthetic`, and refuse if `users` holds any email outside the four synthetic ones unless `--force-dev` is passed (FR-067) | Stops it creating known-password accounts inside a real HR group if the URL ever points at a real DB (audit W2) | Trusting the operator to point it at the right DB |
| Lock key and connection | One shared constant `SYNC_LOCK_KEY: int` (single-bigint form) in `ingestion/base.py`, used by sync (`pg_try_advisory_lock`) and the generator (`pg_advisory_xact_lock`); every per-document transaction runs on the connection that holds the session lock, so a dropped connection fails the sync instead of continuing unlocked | `(int, int)` and `bigint` keys are separate keyspaces; a lock on another connection could silently vanish (audit I1) | Separate lock and work connections |
| Commit unit | One transaction per document change (chunks + ACL arrays + `documents` row + `acl_version` bump); parse/chunk/embed **before** the transaction opens | Gives FR-035/FR-060/FR-061 directly; short transactions; a failure rolls back only that document | One transaction per sync: needs one bump per sync and leaves the stale-cache window the spec rejected |
| Order inside a document change | 1. resolve the manifest entry (missing / unreadable / duplicate / unknown principal → delete + bump, whatever the file contains). 2. parse/chunk/embed. 3. if step 2 fails but the access changed → apply the access change in place (same path as an unparseable file), report `CHANGE_FAILED`/`UNPARSEABLE` for the content | A content failure can never hold back a revoke or short-circuit a fail-closed delete (audit F4; FR-030) | Skipping the whole change on content failure: revoked users keep reading old chunks |
| Affected users for a bump | Inside the transaction: `SELECT allowed_users, allowed_groups FROM documents WHERE id = :id FOR UPDATE` (old ACL, not the start-of-sync snapshot), then one `UPDATE users … WHERE id = ANY(:users) OR id IN (SELECT user_id FROM user_groups WHERE group_id = ANY(:groups))` with old ∪ new lists | Each affected user matched once → exactly +1 (FR-061), Carol counted once | Bumping per group or per list: double-counts multi-group users |
| Membership changes during a sync | Every membership writer (the generator today; any future admin path) takes the sync's advisory lock (`pg_advisory_xact_lock(<key>)`) around its membership writes, so memberships cannot change while a sync is running | Closes the race where a user joins a group between the bump's snapshot and commit and is never bumped (audit F3) | `SELECT … FROM groups FOR UPDATE`: needs `UPDATE` privilege on `groups` for `rag_ingest` |
| Manifest | `data/raw/_access.yaml` (path configurable in `configs/sources.yaml` as `connectors.local.manifest`); YAML with `version`, `documents[]`, `tables[]` | One reviewable file; an access change is a one-line edit (clarification Q1) | Sidecar files, folder-path ACLs (clarification rejected them) |
| Whole vs one-entry failure | Stage 1: `yaml.safe_load` with a loader that rejects duplicate keys; must be a mapping with `version: 1` and list-typed `documents`/`tables` → else FR-054 abort. Stage 2: each entry validated alone with pydantic `strict=True, extra="forbid"`, `users` and `groups` both required (no defaults, strings only) → a bad entry is FR-028 for its file only | Matches the spec's two terms; YAML 1.1 coercion (`NO` → `false`) and silent duplicate keys can't widen access (audit F5) | One model for the whole file: one bad entry aborts everything |
| Manifest paths | Entry paths must be relative POSIX, normalized, no `..`, no backslash, not absolute; two entries for one path → both `UNREADABLE_ENTRY`; entries match only files returned by `list_files()`, which skips symlinks and anything whose `resolve()` is outside the root | A manifest or symlink can't pull in files from outside `data/raw` (e.g. the canary register) (audit F5) | Trusting paths as given |
| Change detection | `documents.content_hash` = SHA-256 of file bytes; access change = sorted resolved id arrays differ from stored `documents.allowed_*` | Uses the existing column; access-only change keeps chunks (FR-057) | mtime: unreliable across copies/volumes |
| Chunk unit | Tokens of the embedder's own tokenizer, excluding special tokens; windows sliced from the original text by tokenizer offset mapping | Chunks always fit the model; text kept byte-exact | Characters: can overflow the model's 512-token limit and get silently truncated |
| Chunk size vs model limit | Effective size = `min(chunking.size, model.max_seq_length - 2)` (= 510 for bge-small); overlap 64 | Config 512 plus `[CLS]`/`[SEP]` would exceed the model limit; a smaller chunk still satisfies FR-016 | Changing the config value: spec says no new values are decided here |
| Embedder | `shared/embeddings.py`: `Embedder` Protocol + `SentenceTransformerEmbedder` (normalized vectors, dim checked against config at load), `get_embedder()` cached per process | One embedder for ingestion, retrieval, cache (FR-019) | Per-module embedders: vectors could drift apart |
| PDF parsing | `pypdf` `extract_text()` page by page | Pure Python, small, good enough for generated PDFs | `unstructured`/`pdfplumber`: heavy deps for no demo gain |
| Concurrent syncs | `pg_try_advisory_lock(SYNC_LOCK_KEY)` on the work connection, held for the whole sync (see "Lock key and connection"); `False` → `SyncRefused`, nothing changed (FR-025) | Works across processes/containers; released automatically if the process dies | Lock file: breaks across containers and on crash |
| Table source tracking | `leave_records.source_id` + owner-only `table_sources(source_id, table_name, content_hash)` | Lets a sync replace only rows from that file (FR-043), detect unchanged (FR-023) and delete (FR-048) | Truncate-and-reload every sync: can't report unchanged or support more than one file per table |
| Table registry | Code dict `PREDEFINED_TABLES` in `ingestion/tables.py` (`leave_records` → description, columns, `owner_column="user_id"`, CSV owner field `owner_email`) plus a hard-coded deny-list of the FR-046 core tables | Source files can never create or target arbitrary tables (FR-045, FR-046) | Reading targets from the DB schema: any new table would become loadable |
| Owner-scoping check before registering | `to_regclass('public.<name>')`; `relrowsecurity AND relforcerowsecurity`; `owner_column` exists in `pg_attribute`; in `pg_policies`, every permissive policy with `cmd IN ('SELECT','ALL')` whose roles include PUBLIC or any role `r` with `pg_has_role('rag_reader', r, 'MEMBER')` has `qual` = `(<owner_column> = app_current_user())`, and there is at least one (policies scoped only to `rag_ingest` ignored) | Forced RLS alone would pass a `USING (true)` policy; `FOR ALL` policies and policies on roles `rag_reader` belongs to also reach it (audit F7, W3) | `pg_class` flags only |
| Catalog columns | `table_catalog.columns` lists `leave_type, start_date, end_date, days, note` (and the owner column); **not** `source_id` | Internal file paths have no use in generated SQL (audit F10) | Listing every column |
| Sync report & logs | `SyncReport` holds counts, relative paths, `SkipReason` codes and, for unknown principals only, the unknown email or group name (acceptance 1.4); exceptions recorded by class name only; ingestion engine created with `hide_parameters=True, echo=False`; no `exc_info`/`log.exception` in ingestion; `__main__` catches `BaseException` and prints only `type(exc).__name__`; `ValidationError`s never stringified; `pypdf` and `sentence_transformers` loggers capped at WARNING | SQLAlchemy errors echo bound parameters and pydantic errors echo `input_value` (the note, i.e. a canary); enum codes can't leak text (FR-041, audit F8) | Logging `str(exc)` or tracebacks |
| Canaries | Deterministic: `CANARY-<NAME>-<first 10 hex of sha256(fixed salt + email)>`; register at `data/processed/canaries.json` (outside `data/raw`, git-ignored); generator and sync both refuse to run if the register path resolves inside the source root | Re-runs produce the same canaries (FR-010); register never ingested even with a wrong `--root` (FR-009, audit F9) | Random + persisted: lost register ⇒ new canaries |
| Generator idempotence | Upsert users by email (keep existing hash), groups by name; memberships via `INSERT … ON CONFLICT DO NOTHING RETURNING` / `DELETE … RETURNING` under the sync advisory lock; bump `acl_version` only for rows actually returned | No change ⇒ no bump (FR-062); real change ⇒ +1 (FR-036) | Re-hashing passwords or delete-and-recreate: churn and spurious bumps |
| How sync is run | CLI `uv run python -m rag.ingestion sync` (`ingestion/__main__.py`); arq worker job deferred | The demo needs only an operator command | API endpoint: would put the ingest URL in the API process |

## Data model

- **`leave_records`** (existing, 001): add `note text NOT NULL DEFAULT ''` (holds the owner's
  canary, FR-058) and `source_id text` (relative path of the CSV that loaded the row; `NULL` for
  rows not loaded by ingestion). RLS policy `leave_records_owner` unchanged and covers both
  columns; `rag_reader` keeps table-level `SELECT`.
- **`table_sources`** (new, bookkeeping): `source_id text PRIMARY KEY`, `table_name text NOT
  NULL`, `content_hash text NOT NULL`, `loaded_at timestamptz NOT NULL DEFAULT now()`. `ENABLE` +
  `FORCE ROW LEVEL SECURITY`, one policy `table_sources_ingest_write FOR ALL TO rag_ingest`, and an
  explicit `REVOKE ALL ON table_sources FROM PUBLIC, rag_app, rag_reader` (0001's `REVOKE ALL`
  only covered tables that existed then). Holds paths and hashes only, no user data.
- **`documents`** / **`chunks`** (existing): no schema change. `source='local'`,
  `source_id` = POSIX path relative to the source root (document identity), `content_hash` =
  SHA-256 hex, `allowed_users`/`allowed_groups` = resolved uuids, sorted, de-duplicated, written
  to the `documents` row; chunk ACLs are always copied **in SQL** from that row (`INSERT … SELECT
  … FROM documents d`, `UPDATE chunks c SET allowed_users = d.allowed_users, allowed_groups =
  d.allowed_groups FROM documents d WHERE d.id = c.document_id AND d.id = :id`), so they cannot
  drift from the document (audit F12).
- **`table_catalog`** (existing): one row per loaded predefined table; `columns` jsonb lists
  name/type/description including `note`, excluding `source_id`; `owner_column='user_id'`.
- **Role `rag_ingest`** (new): flags and grants as in Decisions "Writer role". No access to
  `users.password_hash`, `audit_log`, or any `CREATE`/role privilege.
- **Migration**: `0002_ingestion.py`: create `rag_ingest` (flags re-asserted every run, like
  0001); the two `leave_records` columns; `CREATE TABLE table_sources` with RLS as above; an index
  on `leave_records (source_id)`; the `*_ingest_write` policies and grants. No change to existing
  `rag_app`/`rag_reader` grants or SELECT policies. Downgrade drops the table, columns, policies
  and grants (role kept, as 0001 does).
- **Spec sync (same PR)**: Assumptions and Key Entities updated for `source_id`, `table_sources`
  and the `rag_ingest` role; FR-030 extended to content that cannot be chunked or embedded; new
  FR-065 (ingest role privileges) and FR-066 (ingest credentials never in the request process).
- **State changes** (each row is one transaction, ending with the `acl_version` bump for
  old ∪ new affected users, or no bump where noted):
  - new file → insert document + chunks → bump users who can now see it.
  - content changed → delete old chunks, insert new, update hash (and ACLs if changed) → bump
    old ∪ new readers once (FR-022, FR-034, FR-061).
  - access-only change → `UPDATE` ACL arrays on `documents` and all its `chunks` in place
    (FR-030, FR-057) → bump old ∪ new.
  - access change on a file whose content can't be parsed, chunked or embedded → same in-place
    ACL update, old chunks kept, content failure reported (FR-015, FR-030).
  - file deleted, or entry missing/unreadable/unknown principal → delete document (chunks
    cascade) → bump previous readers (FR-028, FR-029, FR-032, FR-033).
  - unchanged → nothing, no bump (FR-021).
  - any error inside → rollback; document, chunks and `acl_version` as before (FR-035); reported.
  - table file → one transaction: validate every row (owners resolved) first, then `DELETE …
    WHERE source_id`, `INSERT` rows, upsert `table_sources` and `table_catalog`; no bump.
    Unknown owner or any error → rollback, previous rows kept (FR-047, FR-064).
  - table file gone → delete its rows and `table_sources` row; delete the catalog row if the
    table has no rows left, counted on the `rag_ingest` connection (FR-048).
  - generator membership insert/delete → bump that user, same transaction, under the sync
    advisory lock (FR-036).
- **Notes for spec 004** (not built here): SQL results, including `note`, are untrusted data and
  must be quoted, never put in a system prompt (invariant 5); "table not in catalog" and "0 rows"
  must produce the same answer, since catalog presence depends on other users' rows (invariant 6).
  `leave_records.source_id` is readable by `rag_reader` (own rows only) but is not in the catalog;
  generated SQL should not select it (it holds only the CSV path).
- **Note for spec 003** (not built here): the question pipeline must read the user's
  `acl_version` for the cache key **before** retrieval; reading it after would cache an answer
  retrieved before a revoke under the new version (invariant 2).

## Interfaces

- **Protocols** (`src/rag/ingestion/base.py`):
  - `Connector`: `root: Path`; `list_files() -> list[SourceFile]` (excludes the manifest,
    FR-056); `read_manifest() -> Manifest` (raises `ManifestUnusable`, FR-054);
    `read_bytes(file: SourceFile) -> bytes`.
  - `IngestionStore`: `lock() -> ContextManager[bool]`; `current_documents() -> dict[str,
    StoredDocument]`; `resolve_users(emails) -> dict[str, UUID]`; `resolve_groups(names) ->
    dict[str, UUID]`; `write_document(change: DocumentChange) -> None`;
    `update_acl(source_id, allowed_users, allowed_groups) -> None`;
    `delete_document(source_id) -> None`; `load_table(load: TableLoad) -> None`;
    `remove_table_source(source_id) -> None`; `table_sources() -> dict[str, str]`. Each
    mutating method is one transaction including its `acl_version` bump.
  - Value types (frozen dataclasses): `SourceFile(path, kind)`, `Manifest`, `DocumentEntry(path,
    users, groups)`, `TableEntry(path, table)`, `Chunk(ordinal, text, embedding)`,
    `SkipReason` (enum: `UNSUPPORTED_TYPE`, `UNPARSEABLE`, `NO_TEXT`, `NO_MANIFEST_ENTRY`,
    `UNREADABLE_ENTRY`, `UNKNOWN_USER`, `UNKNOWN_GROUP`, `ENTRY_WITHOUT_FILE`, `BAD_TABLE`,
    `UNKNOWN_OWNER`, `CHANGE_FAILED`, `SOURCE_MISSING`, `MANIFEST_UNUSABLE`,
    `REGISTER_IN_SOURCE`), `FileKind`, `TableRow`, `StoredDocument`, `DocumentChange`,
    `TableLoad`; errors `SyncRefused`, `ManifestUnusable`, `SourceMissing`; `SYNC_LOCK_KEY`.
  - Constructors: `LocalConnector(root: Path, manifest_name: str = "_access.yaml")`;
    `SqlIngestionStore(conn: Connection)`: one connection carries the advisory lock and
    every per-document transaction (production: a `rag_ingest` login; tests: an owner
    connection after `SET ROLE rag_ingest`).
- **Shared embedder** (`src/rag/shared/embeddings.py`, exported from `rag.shared`):
  `class Embedder(Protocol): dim: int; max_tokens: int; embed(texts: Sequence[str]) ->
  list[list[float]]; token_offsets(text: str) -> list[tuple[int, int]]`;
  `get_embedder() -> Embedder`.
- **Service entry** (`src/rag/ingestion/service.py`): `sync(connector: Connector, store:
  IngestionStore, embedder: Embedder, *, chunk_size: int, overlap: int) -> SyncReport` (raises
  `SyncRefused` if the lock is held); `run_sync(settings: IngestSettings, sources: SourcesConfig,
  rag: RagConfig) -> SyncReport` wires the real parts (non-secret YAML config only; the sync
  process never loads `rag.shared.Settings`, so it never holds `JWT_SECRET`). `SyncReport`: `added, updated, unchanged, deleted, skipped: int`,
  `issues: list[Issue]` with `Issue(path: str, reason: SkipReason, principal: str | None)`
  (`principal` set only for `UNKNOWN_USER`/`UNKNOWN_GROUP`), `aborted: SkipReason | None`.
- **Ingestion settings** (`src/rag/ingestion/settings.py`): `IngestSettings(BaseSettings)` with
  `ingest_database_url: SecretStr`, `env_file=".env.ingest"`; used only by `run_sync`.
- **CLI**: `python -m rag.ingestion sync` prints the report as JSON; exit 0 on success, 1 on
  abort, 2 if refused. `python scripts/gen_synthetic_data.py [--root data/raw]`.
- **API routes**: None.
- **Files / formats**:
  - Manifest `data/raw/_access.yaml`:
    ```yaml
    version: 1
    documents:
      - path: hr/leave-policy.pdf
        users: []
        groups: [HR]
      - path: private/alice.md
        users: [alice@example.com]
        groups: []
    tables:
      - path: tables/leave_records.csv
        table: leave_records
    ```
  - Leave CSV columns: `owner_email, leave_type, start_date, end_date, days, note`.
  - Canary register `data/processed/canaries.json`: `{"alice@example.com": "CANARY-ALICE-…"}`.
  - Config: `configs/sources.yaml` gains `connectors.local.manifest: _access.yaml`;
    `INGEST_DATABASE_URL` (the `rag_ingest` URL) and `RAG_INGEST_PASSWORD` live in a git-ignored
    `.env.ingest` that no compose service loads (add `.env.ingest` to `.gitignore`: today's `.env`
    pattern matches only that exact name); the generator uses
    `MIGRATION_DATABASE_URL`; generator password from `SYNTHETIC_USER_PASSWORD` (default
    `changeme`, dev only).

## How to verify

1. `docker compose up -d postgres redis`; with `RAG_INGEST_PASSWORD` set, `uv run alembic
   upgrade head` (applies 0002, creates `rag_ingest`).
2. Put `INGEST_DATABASE_URL=postgresql://rag_ingest:…@localhost:5432/rag_assistant` in
   `.env.ingest` (never in `.env`). In pgAdmin, `SELECT rolsuper, rolbypassrls FROM pg_roles WHERE
   rolname = 'rag_ingest'` → `false, false`.
3. `uv run python scripts/gen_synthetic_data.py`: expect `data/raw/_access.yaml`,
   `data/raw/hr/leave-policy.pdf`, four `data/raw/private/*.md`, `data/raw/tables/leave_records.csv`,
   and `data/processed/canaries.json` with four distinct canaries.
4. `uv run python -m rag.ingestion sync`: report shows 5 added documents + 1 table, 0 issues.
5. In pgAdmin as owner: every chunk's `allowed_users`/`allowed_groups` equals its document's;
   the leave-policy chunks list the HR group id and no users; `table_catalog` has `leave_records`.
6. Run step 4 again: all unchanged, `SELECT email, acl_version FROM users` unchanged.
7. Edit the leave-policy entry to `users: [alice@example.com], groups: []`, sync: chunk count
   same, Carol loses access, Alice's and Carol's `acl_version` each +1.
8. Delete `private/bob.md`, sync: its chunks are gone; Bob's `acl_version` +1.
9. `uv run pytest tests/security` passes standalone.

## Source layout

```text
src/rag/ingestion/
├── __init__.py        # public API: sync, run_sync, SyncReport, SkipReason, SyncRefused
├── __main__.py        # CLI: python -m rag.ingestion sync
├── settings.py        # IngestSettings (INGEST_DATABASE_URL from env / .env.ingest only)
├── base.py            # Connector, IngestionStore Protocols; value types; SkipReason
├── manifest.py        # two-stage manifest parsing (whole vs entry)
├── local_connector.py # walks the source root, reads the manifest
├── parse.py           # PDF (pypdf) and text → plain text
├── chunk.py           # token-window chunker over embedder offsets
├── tables.py          # PREDEFINED_TABLES registry, CSV row validation
├── sql_store.py       # IngestionStore on Postgres (rag_ingest), advisory lock, bumps
└── service.py         # sync(): diff, plan per-document changes, build SyncReport
src/rag/shared/embeddings.py
src/rag/shared/db/migrations/versions/0002_ingestion.py
scripts/__init__.py  scripts/gen_synthetic_data.py
tests/unit/ingestion/  tests/unit/shared/test_embeddings.py  tests/unit/test_gen_synthetic_data.py
tests/integration/test_ingestion_sync.py  test_table_loader.py  test_synthetic_data.py
tests/security/test_ingestion_acl.py  test_ingestion_sync_security.py  test_canary_isolation.py
tests/security/test_ingestion_logging.py  test_table_catalog_security.py
```

Test notes: unit tests use a fake `Embedder` (fixed-dim hash vectors, whitespace offsets);
only `tests/unit/shared/test_embeddings.py` loads the real model (CI caches the Hugging Face
directory). DB tests reuse `tests/conftest.py`'s `owner_engine` and `as_role` (gaining
`rag_ingest`), and run ingestion as `rag_ingest` so RLS and grants are exercised; fixtures build
a temporary source folder per test. Extra security tests from the audit:
`tests/security/test_ingest_role.py` (FR-065: flags, no `password_hash`/`audit_log` read, request
roles unchanged, and a real document write plus `acl_version` bump succeed as `rag_ingest`),
`test_ingest_credentials.py` (FR-066: `Settings` has no ingest field; in a fresh subprocess,
importing `rag.api.main` leaves no `rag.ingestion*` module in `sys.modules`; `git check-ignore
.env.ingest` succeeds; `docker-compose.yml` never mentions `.env.ingest`, `INGEST_DATABASE_URL`
or `RAG_INGEST_PASSWORD`), `test_generator_guard.py` (FR-067: refuses with `DATA_MODE=real` and
with a non-synthetic user present), a planted `FOR ALL TO PUBLIC USING (true)` policy that must
make catalog registration refuse in `test_table_catalog_security.py`, a two-connection membership race case and an
"after every scenario, 0 chunks with an ACL ≠ their document's" check in
`test_ingestion_sync_security.py`, a forced-DB-error-with-canary case in
`test_ingestion_logging.py`, manifest path/duplicate cases in `test_ingestion_acl.py`, and
`table_sources` added to `test_db_isolation.py`'s RLS-forced and role-privilege parametrisations.
Note: `test_db_isolation.py` skips without `TEST_ADMIN_DATABASE_URL`; set it locally before
claiming the security suite passes.

## Complexity Tracking

None: no constitution violations.
