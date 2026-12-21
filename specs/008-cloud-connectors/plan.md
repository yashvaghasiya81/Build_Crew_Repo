# Implementation Plan: Cloud Document Sources (Google Drive and OneDrive)

**Branch**: `008-cloud-connectors` | **Date**: 2026-12-18 | **Spec**: [spec.md](./spec.md)

## Summary

Spec 008 lets the ingestion sync read Google Drive and OneDrive folders instead of only the
local folder. Each file's access comes from its own sharing settings, matched to `rag.users`
and `rag.groups`; a file with a public or unknown grant is skipped whole and reported. The
`run_sync()` loop becomes a registry of sources, with each sync scoped to its own `documents.source`
(the column already exists). Stable document identity is the provider's file id, so renames update in
place. Parsers gain DOCX, PPTX, XLSX, HTML and OCR for scanned PDFs, all run on the company's
machine. Source keys live only in `.env.ingest`, read only by the sync process. No schema change:
migration `0002` already provides the `documents.source`/`source_id` columns, the unique key, and
the `rag_ingest` grants.

## Technical Context

**Modules touched**: `src/rag/ingestion/` (`base.py`, `service.py`, `sql_store.py`, `settings.py`,
`parse.py`, `local_connector.py` → `connectors/local.py`; new `connectors/` with `gdrive.py`,
`onedrive.py`, `__init__.py` registry; new `ocr.py`, `office.py`); `configs/sources.yaml`;
`SETUP.md`; `.env.example`; `pyproject.toml`; `Dockerfile` (worker image: tesseract package).

**New dependencies**: `python-docx` (DOCX text), `python-pptx` (PPTX text), `openpyxl` (XLSX
values, read-only), `pypdfium2` (renders PDF pages for OCR; ships as a wheel, so no poppler
binary), `pytesseract` (calls the tesseract binary). Already installed transitively and used
directly now: `httpx` (REST calls to Drive and Graph) and `google-auth` (service-account tokens).
HTML uses the stdlib `html.parser`, so no dependency. No Google or Microsoft SDK packages.
**System package** (not a Python dependency): `tesseract-ocr` in the ingestion image; the
`Dockerfile` today has no ingestion stage, so this is added with the image change.

**Storage**: `documents` (`source`, `source_id`, ACL arrays), `chunks`, `users.acl_version`,
`user_groups`. No new tables or columns. Roles: `rag_ingest` (writer, existing grants);
`rag_app`/`rag_reader` unchanged.

**LLM tasks used**: None. Embeddings use the local `bge-small-en-v1.5`; OCR runs locally.

## Constitution Check

*GATE: must pass before tasks. Re-checked after the design sections below: pass.*

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | **#1** Source groups are matched by name to `groups` in the DB (`resolve_groups`); a source's member list is never read, so it cannot widen membership. Membership is resolved by `app_current_groups()` at query time. **#2** Every ACL change goes through the existing `update_acl`/`write_document` transaction, which bumps `acl_version` for old ∪ new readers (`sql_store._bump`). **#3** Chunk ACL arrays are copied in SQL from the `documents` row (existing `_COPY_ACL_TO_CHUNKS`); the `chunks` RLS policy also applies to the `rag_ingest` writer. Tests FR-008 and FR-010 each check the app-side result, and the DB side is checked by the existing RLS tests in `tests/security/test_ingestion_acl.py`. **#6** Skipped or unknown-principal files are rejected by `reject()` (delete + bump), so no chunk remains and no reason reaches an end user. **#4, #5** not touched. |
| II. Light testing | One security test per touched invariant (five tests in `tests/security/test_cloud_connectors_security.py`, see How to verify); one smoke test per route (`tests/integration/test_cloud_sync_smoke.py`: Drive and OneDrive, with mocked HTTP) that also exercises the new parsers. No per-requirement unit tests. |
| III. Spec-anchored | Every FR maps to a test in the spec (security tests named there) or to a manual/smoke check; tasks follow in `tasks.md`. |
| IV. Module boundaries | `ingestion/__init__.py` exports `sync`, `run_sync`, `SyncReport`, `SkipReason`, `SyncRefused`. Protocols stay in `base.py`. Connectors are behind the registry in `connectors/__init__.py`. Nothing outside `rag.ingestion` imports `connectors/` or `settings.py`. |
| V. Data policy | Real client documents may be read. The only outbound calls are to Google and Microsoft's own APIs, which already hold the files. No LLM is called. Text is embedded and OCR'd on the company's machine. Test runs use synthetic files. `configs/models.yaml` is unchanged. |

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Document identity | `documents.source` = connector name (`gdrive`, `onedrive`, `local`); `documents.source_id` = the provider's file id (local: path) | The column and `UNIQUE (source, source_id)` already exist in 0001; a rename keeps the id, so the document updates in place (FR-004). Replaces the `<source>:<id>` form in the approved plan, which would duplicate what the column already expresses. | Prefixing the id with the source name: redundant and breaks the unique key's meaning |
| Store scoping | `SqlIngestionStore(conn, source)`; `current_documents()`, writes and deletes all use `self.source`. The `SOURCE = "local"` constant goes. | One sync touches one source (FR-013); reuses every existing per-document transaction unchanged | Passing `source` to every store method: wider change for the same effect |
| Who decides access | `Connector.read_acl(file) -> SourceAcl`. The local connector answers from `_access.yaml` (same results as today, including `NO_MANIFEST_ENTRY` and `UNREADABLE_ENTRY`); cloud connectors answer from the provider's sharing data. `_Run.document` has one path for all sources. | The service stays source-agnostic; the manifest behaviour of spec 002 is preserved, and its tests keep passing | `if connector is LocalConnector` branches in the service |
| Skip reasons from the connector | `SourceAcl` carries `skip: SkipReason | None` and `principal`. New codes: `ACL_UNRESOLVABLE` (public, domain or organization link, or a grant with no usable identity) and `SOURCE_UNREACHABLE` (listing or auth failed). | The connector knows why access can't be decided; the codes stay enums so no text leaks (FR-041) | Returning `None` and letting the service guess the reason |
| Own identity | Each connector drops its own identity (the Drive service account's email; the Graph application's id) from the grants before returning `SourceAcl` | A service account is a viewer on the folder it reads, so without this every file would fail as an unknown principal | Adding the service account to `rag.users`: gives an app identity a user row and a read path |
| Google Drive credential | Service account JSON (path in `.env.ingest`), with the client's folder shared to it as read-only. Read via `google-auth` and `httpx` (`files.list`, `permissions.list`, `supportsAllDrives=true`, `includeItemsFromAllDrives=true`). Covers My Drive folders and shared drives; subfolders are walked. | Least privilege: it reads only what is shared with it. Shared drives and My Drive work with one config value (the folder id) | Domain-wide delegation: reads every user's files; per-user OAuth consent: no unattended sync |
| OneDrive business credential | App-only client credentials (`ONEDRIVE_TENANT_ID`, `_CLIENT_ID`, `_CLIENT_SECRET`) with the application permissions `Files.Read.All` and `Sites.Read.All`, granted by the client's admin. Graph `/drives/{id}/items/{id}/children` walks the folder; `/permissions` gives grants. | Unattended and read-only; the same flow as Drive | Delegated user tokens: need a signed-in person and refresh-token rotation |
| OneDrive personal accounts | **Deferred** by decision: this spec covers OneDrive for Business only. Graph does not accept app-only tokens for personal OneDrive, so a later change needs a delegated refresh token from the account's owner (rotating) and its own decision. | Client has not yet applied for personal access; business flow needs no per-person sign-in | Building a half-working personal mode now |
| Group matching | A source group matches `groups.name` by display name, case-insensitively (Drive permission `displayName`; Graph `grantedToV2.group.displayName`). Members are never read (FR-011). | Spec FR-008 says "by name"; rag.groups is the app's group list | Matching on group email or id: no matching field in `rag.groups` |
| User matching | `resolve_users` compares `lower(users.email) = ANY(lower(:emails))`; source emails are lower-cased before the call | Email case must not matter (FR-008) | Storing emails lower-cased: needs a migration and changes spec 002's data |
| Outside collaborators and unresolved identities | A grant to an email that is not in `rag.users` → `UNKNOWN_USER` (existing); a grant Graph gives without an email → `ACL_UNRESOLVABLE`; a public or domain-wide link → `ACL_UNRESOLVABLE`. Any of these skips the whole file (FR-009, FR-010). | Fail closed, as confirmed | Index for the known people only: rejected by the user |
| Rename / move | Same `source_id`, different name or folder → when content and ACL are unchanged, update only `documents.title` (new `update_title`; no bump, since readers don't change). Move out of the configured folder → delete (FR-005). | FR-004 without a re-embed; the title stays right | Treating a rename as delete + insert: duplicates and a re-embed |
| Deletion scope and outages | `run()` deletes only stored documents of this source that the listing did not return. If listing or auth fails (`SourceUnreachable`), the sync aborts with `SOURCE_UNREACHABLE` before any change (FR-006). | Without this an outage would look like "every file deleted" | Treating a failed listing as an empty folder |
| Cloud table files | Cloud connectors return only `DOCUMENT` or `UNSUPPORTED` kinds. CSV from cloud sources is `UNSUPPORTED_TYPE`. | Tables and the SQL route stay local (spec 002/004); spec 008 adds documents only | Loading CSV from Drive: would bypass the predefined-table registry |
| Office parsing | `python-docx`, `python-pptx`, `openpyxl` (read-only, values only, formulas not evaluated); HTML via stdlib `html.parser` with script/style dropped. Before any library sees a file, `zipfile` checks total uncompressed size, entry count and nesting (zip-bomb guard); page, slide and sheet caps; any exception becomes `ParseError`. | Small, widely used libraries; no formula or macro execution; limits stop expansion attacks (FR-015) | `unstructured` or `markitdown`: heavy dependency trees; Pandoc: external binary |
| XML entity safety | The Office libraries' parsers must not resolve external entities. Checked by a test with a crafted DOCX (FR-015); if a library resolves them, the file is rejected before parsing. | XXE is the main risk in the XML inside Office files | Trusting the defaults without a test |
| OCR | Only when pypdf returns no text. `pypdfium2` renders each page at 300 dpi; `pytesseract` runs the local `tesseract` binary. Page cap 50, timeout per page. | Keeps document text on the company's machine (FR-018, data policy). No poppler, so the image needs only the tesseract package. | Cloud OCR (Google Vision, Textract): sends document text out. `pdf2image`: needs the poppler binary |
| Credentials | `SourceCredentials(BaseSettings, env_file=".env.ingest")`: `GDRIVE_SERVICE_ACCOUNT_FILE` (path to a JSON key kept outside the repo), `ONEDRIVE_TENANT_ID`, `ONEDRIVE_CLIENT_ID`, `ONEDRIVE_CLIENT_SECRET` (`SecretStr`), `ONEDRIVE_PERSONAL_REFRESH_TOKEN` (`SecretStr`). Read in `run_sync` only, never imported by `rag.api`. Each connector gets only its own values. | Same boundary as `INGEST_DATABASE_URL` (spec 002, FR-066); a secret can't reach the API by import | Fields on `rag.shared.Settings`: loaded by the API and worker |
| Sources config | `configs/sources.yaml` keeps non-secret fields only: `gdrive: {enabled, folder_id}`, `onedrive: {enabled, folder_path}` (OneDrive for Business only). `run_sync()` runs every enabled source in file order, one sync and one lock each. | No secrets in YAML (spec FR-020); each source is independent (FR-001, FR-013) | One combined sync across sources: one failure would block all |
| Sync entry and CLI | `run_sync(settings=None, only: str | None = None) -> dict[str, SyncReport]`; the CLI prints `{source: report}` and takes `--source NAME`. Exit 1 if any source aborted, 2 if refused. | Operators can sync one source without touching the others | Single report: loses per-source counts |
| Report content | `SyncReport` keeps counts, relative or provider paths, reason codes, and the unknown principal names (FR-016). Never a token, key, file body or provider error text. | Matches spec 002's rule (FR-041) | Logging provider error bodies: may echo document names or tokens |

## Data model

- **None** for schema. `documents`, `chunks`, `users`, `groups`, `user_groups` and the
  `rag_ingest` grants already cover this feature. Spec 002's migration `0002_ingestion.py` and
  0001's `UNIQUE (source, source_id)` are reused as is.
- **Values written per source**: `documents.source` = `gdrive` | `onedrive`; `source_id` =
  provider file id; `title` = file name; `content_hash` = SHA-256 of the downloaded bytes.
- **State changes** (same transaction rules as spec 002: one transaction per document, bump for
  old ∪ new readers):
  - new file → insert document and chunks, bump new readers (existing).
  - content changed → rewrite chunks, bump old ∪ new readers (existing).
  - sharing changed only → `update_acl`, bump old ∪ new readers (existing, FR-012).
  - renamed only (new `update_title`) → update `documents.title`, no bump (new, FR-004).
  - file missing from the listing, or moved out of the folder → delete document, bump readers (existing `delete_document`, FR-005).
  - listing or auth failed → no change; the sync aborts before the first write (FR-006).
  - any grant unresolvable or unknown → file rejected: delete and bump previous readers (existing `reject`, FR-009/FR-010).

## Interfaces

- **Protocol** (`src/rag/ingestion/base.py`):
  - `Connector` (changed): `source: str` (class attribute, e.g. `"gdrive"`); `load() -> None`
    (local: reads the manifest, may raise `ManifestUnusable`; cloud: obtains a token, may raise
    `SourceUnreachable`); `list_files() -> list[SourceFile]` (may raise `SourceMissing` or
    `SourceUnreachable`); `read_bytes(file: SourceFile) -> bytes`; `read_acl(file: SourceFile) ->
    SourceAcl`.
  - `SourceAcl` (frozen dataclass): `emails: tuple[str, ...]`, `groups: tuple[str, ...]`,
    `skip: SkipReason | None`, `principal: str | None`. When `skip` is set, the other fields are
    ignored.
  - `SourceUnreachable(Exception)`: the source can't be listed or authenticated; message never
    returned.
  - `SkipReason` (added): `ACL_UNRESOLVABLE`, `SOURCE_UNREACHABLE`.
  - `IngestionStore` (changed): `current_documents() -> dict[str, StoredDocument]` (this source
    only); new `update_title(source_id: str, title: str) -> None` (one transaction, no bump).
    `SqlIngestionStore(conn: Connection, source: str)`.
- **Connector implementations** (`src/rag/ingestion/connectors/`):
  - `LocalConnector` (moved from `local_connector.py`, unchanged behaviour): `read_acl` returns
    the manifest's grants or `NO_MANIFEST_ENTRY` / `UNREADABLE_ENTRY`; `list_files` drops CSV
    tables from its kinds only when the source is not local (no change for local).
  - `GDriveConnector(folder_id: str, service_account_file: Path)`: `source = "gdrive"`.
  - `OneDriveConnector(folder_path: str, creds: SourceCredentials)` (business only):
    `source = "onedrive"`.
  - Each cloud connector: `httpx.Client(timeout=30)` with retry on 429/5xx (max 3); exceptions
    mapped to `SourceUnreachable` or `SkipReason`; bodies never logged.
- **Registry** (`src/rag/ingestion/connectors/__init__.py`): `REGISTRY: dict[str, Callable[
  [SourcesConfig, SourceCredentials], Connector]]` keyed by `local`, `gdrive`, `onedrive`;
  `build(name, sources, creds) -> Connector`.
- **Service entry** (`src/rag/ingestion/service.py`): `sync(connector, store, embedder, *,
  chunk_size, overlap, register_path=None) -> SyncReport` (signature unchanged; the store is
  already bound to the source); `run_sync(settings: IngestSettings | None = None, only: str |
  None = None) -> dict[str, SyncReport]`.
- **Settings** (`src/rag/ingestion/settings.py`): `IngestSettings` (unchanged);
  `SourceCredentials(BaseSettings)` with `env_file=".env.ingest"` and the fields listed in
  Decisions; `SourcesConfig` (pydantic, `extra="forbid"`) for `configs/sources.yaml`.
- **CLI**: `python -m rag.ingestion sync [--source gdrive|onedrive|local]` prints `{source:
  report}` as JSON. Exit 0 if every run completed; 1 if any aborted; 2 if refused.
- **API routes**: None.
- **Files / formats**:
  - `configs/sources.yaml`:
    ```yaml
    connectors:
      local:    { enabled: true,  root: data/raw, manifest: _access.yaml }
      gdrive:   { enabled: false, folder_id: "<Drive folder id>" }
      onedrive: { enabled: false, folder_path: "/Client Docs" }
    ```
  - `.env.ingest` (git-ignored, read only by the sync): `INGEST_DATABASE_URL` (existing),
    `GDRIVE_SERVICE_ACCOUNT_FILE`, `ONEDRIVE_TENANT_ID`, `ONEDRIVE_CLIENT_ID`,
    `ONEDRIVE_CLIENT_SECRET`. (No personal-account token in this spec.)
  - Formats read: PDF, TXT, MD (existing); DOCX, PPTX, XLSX, HTML (new); scanned PDF via OCR.

## How to verify

1. `docker compose up -d postgres redis`; `uv run alembic upgrade head` (no new migration).
2. Share one test folder with the Drive service account (reader). In `.env.ingest` set
   `GDRIVE_SERVICE_ACCOUNT_FILE`; set `gdrive.enabled: true` and `folder_id` in `sources.yaml`.
   Use synthetic files only: one shared with an existing user, one with an unknown email, one
   with "anyone with the link".
3. `uv run python -m rag.ingestion sync --source gdrive`: expect the shared file added, the
   unknown-email file skipped with that email in `issues`, and the public-link file skipped as
   `acl_unresolvable`.
4. In pgAdmin as owner: `SELECT source, source_id, title FROM documents` shows `gdrive` rows
   keyed by file id; the user sees only the file shared with them.
5. Rename a file in Drive, sync: same `source_id`, new `title`, `acl_version` unchanged.
6. Stop the network or revoke the key, sync: the report shows `source_unreachable` and the
   document count is unchanged.
7. `sync --source local` still gives the spec 002 results (the 002 smoke test).
8. `uv run pytest tests/security/test_cloud_connectors_security.py -q` and
   `uv run pytest tests/integration/test_cloud_sync_smoke.py -q` while building; the full suite
   once at the end.

## Source layout

```text
src/rag/ingestion/
├── __init__.py          # public API: sync, run_sync, SyncReport, SkipReason, SyncRefused
├── __main__.py          # CLI: sync [--source]
├── settings.py          # IngestSettings, SourceCredentials, SourcesConfig
├── base.py              # Connector, IngestionStore, SourceAcl, SourceUnreachable, SkipReason
├── manifest.py          # unchanged
├── parse.py             # dispatch by extension; PDF, text, HTML
├── office.py            # DOCX, PPTX, XLSX with zip guard
├── ocr.py               # scanned-PDF fallback (pypdfium2 + tesseract)
├── chunk.py             # unchanged
├── tables.py            # unchanged (local only)
├── sql_store.py         # store bound to a source; update_title
├── service.py           # per-source sync; run_sync loops sources
└── connectors/
    ├── __init__.py      # REGISTRY, build()
    ├── local.py         # moved from local_connector.py
    ├── gdrive.py
    └── onedrive.py      # OneDrive for Business
tests/security/test_cloud_connectors_security.py
tests/integration/test_cloud_sync_smoke.py
tests/fixtures/cloud/   # synthetic recorded API responses and sample files
```

## Complexity Tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| None | | |

## Open items (for you before `/speckit-tasks`)

- **OneDrive personal accounts**: resolved. Deferred until the client applies for them (your
  decision). Not in this spec's tasks.
- **Service account**: the Drive folder must be shared with the service account as reader. The
  client must create it, and it is the only Drive credential this spec uses.
- **Admin consent**: the Graph app needs admin consent for `Files.Read.All` and `Sites.Read.All`
  before the first sync.
