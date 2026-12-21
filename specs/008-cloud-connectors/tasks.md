# Tasks: Cloud Document Sources (Google Drive and OneDrive for Business)

**Input**: `specs/008-cloud-connectors/plan.md` (design, decisions, interfaces) and `spec.md` (user stories P1–P3, FR-001–FR-022).

**Scope**: Google Drive (My Drive and shared drives) and OneDrive for Business. Personal OneDrive is deferred (not in these tasks).

**Testing (light mode)**: only the security tests named in the spec (`tests/security/test_cloud_connectors_security.py`, tagged `@pytest.mark.spec("008", "FR-###")`) and one smoke test per route (`tests/integration/test_cloud_sync_smoke.py`). No per-requirement unit tests. While building, run only the file you touched (`uv run pytest <file> -q`); run the full suite once at the end.

**Organization**: Phase 2 is the shared refactor every story needs. Each user story then has its own phase. Phase 2 is a checkpoint: the existing local sync must still pass.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no unfinished dependency)
- **[Story]**: US1–US5, only in user story phases

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: dependencies, config placeholders, and fixtures used by later phases

- [x] T001 Add `python-docx`, `python-pptx`, `openpyxl`, `pypdfium2`, `pytesseract`, `httpx` and `google-auth` to the `dependencies` list in `pyproject.toml`, then run `uv sync`
- [x] T002 [P] Add the placeholder keys `GDRIVE_SERVICE_ACCOUNT_FILE`, `ONEDRIVE_TENANT_ID`, `ONEDRIVE_CLIENT_ID`, `ONEDRIVE_CLIENT_SECRET` (no real values) to `.env.example`, and add a "Cloud sources" section to `SETUP.md` covering the Drive folder share and OneDrive admin consent
- [x] T003 [P] Add the `tesseract-ocr` system package to the ingestion image stage in `Dockerfile`
- [x] T004 [P] Create synthetic fixtures under `tests/fixtures/cloud/`: a recorded Drive `files.list` and `permissions.list` response set, a recorded Graph children and permissions set, one DOCX, PPTX, XLSX and HTML sample each, a scanned-style PDF (image only), a zip-bomb DOCX, and a DOCX with an external entity reference. Use synthetic text only.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: the source-agnostic core. Every user story depends on these.

**⚠️ CRITICAL**: no user story work starts until this phase passes its checkpoint.

**Requirements covered**: FR-001, FR-013 (structure), FR-020, FR-022 (boundary).

- [x] T005 Extend `src/rag/ingestion/base.py`: add `SkipReason.ACL_UNRESOLVABLE` and `SkipReason.SOURCE_UNREACHABLE`; add the frozen dataclass `SourceAcl(emails, groups, skip, principal)`; add `SourceUnreachable(Exception)`; change the `Connector` Protocol to `source: str`, `load()`, `list_files()`, `read_bytes(file)`, `read_acl(file) -> SourceAcl` (remove `read_manifest` from the Protocol)
- [x] T006 Move `src/rag/ingestion/local_connector.py` to `src/rag/ingestion/connectors/local.py`. `source = "local"`; `load()` reads and parses the manifest (`ManifestUnusable` propagates); `read_acl()` returns the manifest's grants, or `SourceAcl(skip=NO_MANIFEST_ENTRY)` / `UNREADABLE_ENTRY`, with no behaviour change. Delete the old file. Update imports in `tests/unit/ingestion/test_local_connector.py` and `tests/security/test_ingestion_*.py`.
- [x] T007 Refactor `src/rag/ingestion/sql_store.py`: `SqlIngestionStore(conn, source)`; remove the `SOURCE = "local"` constant and use `self.source` everywhere; `current_documents()` returns this source only; add `update_title(source_id, title)` as one transaction with no `acl_version` bump; change `resolve_users` to `lower(email) = ANY(lower(:emails))` and `resolve_groups` to a case-insensitive name match
- [x] T008 Refactor `_Run.document` in `src/rag/ingestion/service.py` to take its access list from `connector.read_acl(file)`: a set `skip` becomes `reject(...)`; otherwise build `_Acl` from `emails`/`groups` and keep the existing unknown-principal handling. The manifest-specific branches move out of the service.
- [x] T009 In `src/rag/ingestion/service.py`, have `run()` call `connector.load()` before listing (`ManifestUnusable` → abort `MANIFEST_UNUSABLE`; `SourceUnreachable` → abort `SOURCE_UNREACHABLE` with no change). Use `store.current_documents()` for this source only.
- [x] T010 Add `SourcesConfig` (pydantic, `extra="forbid"`, one section per connector) and `SourceCredentials(BaseSettings)` in `src/rag/ingestion/settings.py`, with `env_file=".env.ingest"` and `SecretStr` fields `GDRIVE_SERVICE_ACCOUNT_FILE` (path), `ONEDRIVE_TENANT_ID`, `ONEDRIVE_CLIENT_ID`, `ONEDRIVE_CLIENT_SECRET`. No personal-account field.
- [x] T011 Create `src/rag/ingestion/connectors/__init__.py` with `REGISTRY` (keys `local`, and later `gdrive` and `onedrive`) and `build(name, sources, creds) -> Connector`
- [x] T012 Change `run_sync()` in `src/rag/ingestion/service.py` to loop over the enabled sources in `configs/sources.yaml` (one `sync` and one lock each) and return `dict[str, SyncReport]`. Add `--source NAME` to `src/rag/ingestion/__main__.py`; the CLI prints `{source: report}` and exits 1 if any run aborted. Export `run_sync` and `SyncReport` from `src/rag/ingestion/__init__.py`.
- [x] T013 Update `configs/sources.yaml` to the new shape: `local` (unchanged), `gdrive: {enabled: false, folder_id: ""}`, `onedrive: {enabled: false, folder_path: "/"}` (business only). Remove the "local only" comment.
- [x] T014 [P] Write the security tests `test_credentials_absent_from_api_and_config` and `test_credentials_absent_from_logs_and_report` in `tests/security/test_cloud_connectors_security.py` (tagged `@pytest.mark.spec("008", "FR-020")` and `"FR-022"`). The first checks that `rag.api` does not import `rag.ingestion.settings`, that `SourceCredentials` is absent from `rag.shared.Settings`, and that no secret-looking value is in `configs/sources.yaml`. The second runs a sync with a fake secret and asserts it appears in no log line or `SyncReport.to_dict()`.
- [x] T015 Make the existing ingestion tests pass with the new signatures: `tests/integration/test_ingestion_sync.py`, `tests/security/test_ingestion_acl.py`, `tests/security/test_ingestion_sync_security.py`, `tests/security/test_ingestion_logging.py`. Only the names and signatures change; no expectation changes.

**Checkpoint**: run `uv run pytest tests/integration/test_ingestion_sync.py tests/unit/ingestion -q` and `uv run pytest tests/security/test_ingestion_acl.py tests/security/test_ingestion_sync_security.py tests/security/test_ingestion_logging.py -q`. Local sync results match spec 002 exactly.

---

## Phase 3: User Story 1 - Google Drive documents answer questions for the people they are shared with (Priority: P1) 🎯 MVP

**Goal**: a Google Drive folder (My Drive or a shared drive) is indexed. Each file is visible only to the users and groups its sharing names. Unknown or public grants skip the file.

**Independent Test**: sync one Drive test folder with three files shared with three different people (synthetic). Each person gets a cited answer from their own file only. A file with an unknown-email grant is skipped and reported.

**Requirements covered**: FR-002, FR-004, FR-007, FR-008, FR-009 (Drive case), FR-010, FR-011, FR-012, FR-021.

### Security tests for User Story 1 (write first; they fail until T019–T021 land)

- [x] T016 [US1] Create `tests/security/test_cloud_connectors_security.py` with an `httpx.MockTransport` fake for Drive, as in `tests/security/test_ingestion_acl.py` (same `rag_ingest` role and DB fixtures). Add `test_access_matches_sharing_settings_only` (`@pytest.mark.spec("008", "FR-008")`) and `test_group_members_from_source_ignored` (`"FR-011"`), both using Drive permission fixtures.
- [x] T017 [US1] In the same file, add `test_public_link_file_is_not_indexed` (`"FR-009"`, Drive `anyone` and `domain` permission types), `test_unknown_principal_fails_closed` (`"FR-010"`, an email not in `rag.users`) and `test_sharing_change_bumps_acl_version` (`"FR-012"`, a permission-only change bumps `acl_version` for old ∪ new readers and does not re-embed).

### Implementation for User Story 1

- [x] T018 [US1] Implement `GDriveConnector(folder_id, service_account_file)` in `src/rag/ingestion/connectors/gdrive.py`: `source = "gdrive"`; a token from `google-auth`; `httpx.Client(timeout=30)` with retry on 429/5xx (max 3); `list_files()` walks the folder recursively with `files.list` (`supportsAllDrives=true`, `includeItemsFromAllDrives=true`); a shortcut or item outside the folder is not followed (FR-007); `read_bytes()` uses `files.get` with `alt=media`; `load()` obtains the token and raises `SourceUnreachable` on failure
- [x] T019 [US1] In `gdrive.py`, implement `read_acl(file)` from `permissions.list`: `user` → email (lower-cased); `group` → `displayName` as the group name; `anyone` or `domain` → `SourceAcl(skip=ACL_UNRESOLVABLE)`; drop the service account's own identity from the grants (FR-021 stays read-only); the owner counts as a reader
- [x] T020 [US1] Register `gdrive` in `REGISTRY` in `src/rag/ingestion/connectors/__init__.py`, building `GDriveConnector` from `SourcesConfig.gdrive` and `SourceCredentials`
- [x] T021 [US1] Confirm in `src/rag/ingestion/service.py` that an unknown email or group now produces `UNKNOWN_USER` / `UNKNOWN_GROUP` with the principal name from `SourceAcl`, and that the file is rejected whole (FR-010)

### Smoke test for User Story 1

- [x] T022 [US1] Create `tests/integration/test_cloud_sync_smoke.py::test_gdrive_sync_gives_access_to_named_user` with the mocked Drive fixtures from T004: sync runs, a named user gets chunks with their id in `allowed_users`, and the unknown-email file is absent and listed in the report

**Checkpoint**: `uv run pytest tests/security/test_cloud_connectors_security.py -q -k "access or group or public or unknown or sharing"` and `uv run pytest tests/integration/test_cloud_sync_smoke.py -q -k gdrive` pass. Drive is usable on synthetic data.

---

## Phase 4: User Story 2 - OneDrive documents follow the same rules (Priority: P1)

**Goal**: an OneDrive for Business folder is indexed under the same access rules. Anonymous and organization-wide links skip the file. Personal OneDrive is out of scope.

**Independent Test**: sync one OneDrive test folder with one file shared with a named user and one shared through an "anyone with the link" link. The named user gets an answer from the first; nobody gets an answer from the second.

**Requirements covered**: FR-003, FR-009 (OneDrive case), FR-010 (OneDrive case), FR-020 (business keys).

### Security tests for User Story 2

- [x] T023 [US2] Extend the tests in `tests/security/test_cloud_connectors_security.py` for OneDrive: `test_public_link_file_is_not_indexed` also covers Graph `link.scope` `anonymous` and `organization` (`FR-009`), and a grant with no email (`grantedToV2.user` without `email`) → `ACL_UNRESOLVABLE`. Use the Graph fixtures from T004.

### Implementation for User Story 2

- [x] T024 [US2] Implement `OneDriveConnector(folder_path, creds)` in `src/rag/ingestion/connectors/onedrive.py` (`source = "onedrive"`): `load()` posts client credentials to `login.microsoftonline.com/{tenant}/oauth2/v2.0/token` (scope `https://graph.microsoft.com/.default`); raises `SourceUnreachable` on failure; the token is held as `SecretStr`
- [x] T025 [US2] In `onedrive.py`, implement `list_files()` with `/drives/{drive}/root:{folder_path}:/children` and `@odata.nextLink` paging, recursing into folders; `read_bytes()` with `/items/{id}/content`; file identity is the Graph item id
- [x] T026 [US2] In `onedrive.py`, implement `read_acl(file)` from `/items/{id}/permissions`: `link.scope` `anonymous` or `organization` → `ACL_UNRESOLVABLE`; `grantedToV2.user.email` → email (lower-cased); a user with no email → `ACL_UNRESOLVABLE`; `grantedToV2.group.displayName` → group name; pending `invitations` with an email → that email; drop the application's own identity
- [x] T027 [US2] Register `onedrive` in `REGISTRY` in `src/rag/ingestion/connectors/__init__.py`

### Smoke test for User Story 2

- [x] T028 [US2] Add `test_onedrive_sync_gives_access_to_named_user` to `tests/integration/test_cloud_sync_smoke.py` with the Graph fixtures from T004

**Checkpoint**: `uv run pytest tests/security/test_cloud_connectors_security.py -q -k "public or unknown"` and `uv run pytest tests/integration/test_cloud_sync_smoke.py -q -k onedrive` pass.

---

## Phase 5: User Story 3 - Sources sync independently and renames do not duplicate (Priority: P2)

**Goal**: a sync of one source never changes another source's documents. A failed listing leaves the source unchanged. A rename updates the document's title in place.

**Independent Test**: index a Drive file and a OneDrive file. Sync only Drive after deleting its file: the OneDrive document stays. Rename a OneDrive file and sync: the document count does not change.

**Requirements covered**: FR-004, FR-005, FR-006, FR-013.

### Security test for User Story 3

- [x] T029 [US3] Add `test_sync_leaves_other_sources_untouched` (`@pytest.mark.spec("008", "FR-013")`) to `tests/security/test_cloud_connectors_security.py`: documents from two sources are seeded, one source is synced with deletions and a rejected file, and the other source's documents and chunk ACLs are byte-identical afterwards

### Implementation for User Story 3

- [x] T030 [US3] In `src/rag/ingestion/service.py` `_Run.document`, when the content hash and ACL match but the file name differs from the stored title, call `store.update_title(source_id, title)` with no `acl_version` bump (FR-004)
- [x] T031 [US3] In `src/rag/ingestion/service.py`, confirm that a `SourceUnreachable` raised by `list_files()` aborts with `SOURCE_UNREACHABLE` before any write, so existing documents are not deleted (FR-006)

### Smoke test for User Story 3

- [x] T032 [US3] Add `test_outage_keeps_documents_and_rename_keeps_id` to `tests/integration/test_cloud_sync_smoke.py`: after a successful sync, a `SourceUnreachable` run leaves the document count unchanged; a renamed file keeps its `source_id` and gets the new title, with no new document

**Checkpoint**: `uv run pytest tests/security/test_cloud_connectors_security.py -q -k other_sources` and `uv run pytest tests/integration/test_cloud_sync_smoke.py -q -k "outage or rename"` pass.

---

## Phase 6: User Story 4 - Administrators see who must be added (Priority: P2)

**Goal**: each unknown email or group is listed once in the report, so an admin can add it and re-run.

**Independent Test**: sync a folder with one file naming an unknown email and one naming an unknown group. The report lists each once, both files are skipped; after the user is added, the next sync indexes the file.

**Requirements covered**: FR-010 (report), FR-016.

### Implementation for User Story 4

- [x] T033 [US4] In `src/rag/ingestion/base.py` (`SyncReport.to_dict`) or `service.py`, deduplicate `issues` by `(reason, principal)` so each unknown principal appears once while its file counts still reflect every skip (FR-016)

### Smoke test for User Story 4

- [x] T034 [US4] Add `test_unknown_principal_listed_once_then_indexed` to `tests/integration/test_cloud_sync_smoke.py`: an unknown email appears once in `issues`; after adding the user to `rag.users` (in the test) and syncing again, the file is indexed

**Checkpoint**: `uv run pytest tests/integration/test_cloud_sync_smoke.py -q -k unknown` passes.

---

## Phase 7: User Story 5 - More formats and scanned PDFs (Priority: P3)

**Goal**: DOCX, PPTX, XLSX, HTML and scanned PDFs are indexed. Hostile files are rejected before parsing, and parse errors never reveal content.

**Independent Test**: sync a folder with one sample of each format and one scanned PDF. Each gives a cited answer about its content.

**Requirements covered**: FR-014, FR-015, FR-017, FR-018, FR-019.

### Security tests for User Story 5

- [x] T035 [US5] Add `test_hostile_office_file_rejected` (`@pytest.mark.spec("008", "FR-015")`) to `tests/security/test_cloud_connectors_security.py`: the zip bomb and the external-entity DOCX from T004 are rejected with `ParseError`, the entity is not resolved, and nothing is stored
- [x] T036 [US5] Add `test_parse_failure_reports_code_only` (`"FR-014"`) to the same file: a corrupt file with a canary string in its bytes produces a reason code only, and the canary appears in no log line or report

### Implementation for User Story 5

- [x] T037 [US5] Create `src/rag/ingestion/office.py`: a `zipfile` guard (total uncompressed size, entry count and nesting limits) run before any library; DOCX text via `python-docx`; PPTX via `python-pptx` (slide text frames and tables); XLSX via `openpyxl` read-only, `data_only=True`, values only; sheet and row caps; every exception becomes `ParseError`
- [x] T038 [US5] Add HTML extraction to `src/rag/ingestion/parse.py` with stdlib `html.parser`, dropping `script` and `style`; add `.docx`, `.pptx`, `.xlsx`, `.html`, `.htm` to `DOCUMENT_SUFFIXES` and dispatch them in `extract_text`
- [x] T039 [US5] Create `src/rag/ingestion/ocr.py`: `pypdfium2` renders each page at 300 dpi and `pytesseract` runs the local `tesseract` binary; page cap 50 and a per-page timeout; any failure raises `ParseError`. Call it from `parse._pdf_text` only when pypdf returns no text (FR-018)
- [x] T040 [US5] Confirm the `zipfile` guard in `office.py` rejects the T004 fixtures before python-docx is called, and confirm the external-entity DOCX is not resolved by python-docx's parser; if it is, reject the file before parsing (FR-015)

### Smoke test for User Story 5

- [x] T041 [US5] Add `test_formats_indexed_and_scanned_pdf_ocr` to `tests/integration/test_cloud_sync_smoke.py`: each sample format and the scanned PDF produce chunks whose text contains the expected marker

**Checkpoint**: `uv run pytest tests/security/test_cloud_connectors_security.py -q -k "hostile or parse_failure"` and `uv run pytest tests/integration/test_cloud_sync_smoke.py -q -k formats` pass.

---

## Phase N: Polish & Cross-Cutting Concerns

**Purpose**: close out the spec

- [x] T042 Update `docs/product-brief.md`: the roadmap row for `008-cloud-connectors` (status and scope: Drive and OneDrive for Business; personal OneDrive deferred), and note the connector list in the MVP scope line
- [x] T043 [P] Update the status note at the top of `docs/event-ingestion.md` to reflect that spec 008 covers the Drive and OneDrive connectors and that the push design stays in 007
- [x] T044 [P] Confirm no secret is written anywhere: `grep` the repo for `CLIENT_SECRET`, `private_key` and the test fake secret; the placeholders in `.env.example` must hold no values
- [x] T045 Run the full suite once: `uv run ruff check . && uv run mypy src && uv run pytest`, then `uv run pytest tests/security`. Fix any failure before continuing.
- [x] T046 Set the spec status in `specs/008-cloud-connectors/spec.md` to `Implemented` only after T045 passes and every security requirement has a tagged test (`tests/unit/test_spec_coverage.py`). Tick each task above as done.

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (Phase 1)**: no dependencies
- **Foundational (Phase 2)**: depends on Setup; blocks all user stories
- **User stories (Phases 3–7)**: depend on Phase 2. US1 is the MVP. US2 reuses the connector pattern from US1, so start it after T022. US3 and US4 need US1's Drive path to test end-to-end. US5 is independent of the sources and can run in parallel with US2–US4 once Phase 2 passes.
- **Polish (Phase N)**: depends on all wanted stories

### Within each story

- Security tests are written first and fail until their implementation lands
- Connector before registry; registry before smoke test
- Story checkpoint before the next story starts

### Parallel opportunities

- Phase 1: T002, T003, T004 in parallel
- Phase 2: T014 can be written in parallel with T005–T013
- US5 (T037–T039) in parallel with US2–US4, since they touch `office.py`, `parse.py` and `ocr.py` only
- T043 and T044 in parallel

---

## Implementation Strategy

### MVP first (User Story 1 only)

1. Phase 1 (setup), Phase 2 (foundation and checkpoint)
2. Phase 3 (Google Drive) and its checkpoint
3. **Stop and validate**: a Drive folder with synthetic files gives the access results in the spec

### Incremental delivery

1. Foundation → Drive (MVP)
2. OneDrive for Business (US2)
3. Source independence and renames (US3), unknown-principal report (US4)
4. Formats and OCR (US5)
5. Polish and the full suite

---

## Notes

- `[P]` means a different file with no unfinished dependency
- Personal OneDrive is out of scope. A later spec adds it, with a delegated refresh token and its own decision
- Use only synthetic files and the recorded fixtures in `tests/fixtures/cloud/`; never run a sync against real client data while building
- Commit after each checkpoint
