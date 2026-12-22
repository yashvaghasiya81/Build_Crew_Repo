# Feature Specification: Synthetic data and ingestion (documents, chunk ACLs, tables, sync)

**Feature Branch**: `002-ingestion`

**Created**: 2026-12-17

**Status**: In Progress

**Input**: `docs/product-brief.md`, roadmap row `002-ingestion`: "synthetic data generator (4 users,
2 groups, a canary token per user in private docs and rows); ingestion (local connector, parse,
chunk, shared embeddings, chunk ACL, table loader + catalog, delete/ACL sync that bumps
`acl_version`)". Must prove: "ACL captured on chunks; a deleted file is removed; an ACL change
reaches the chunks and bumps `acl_version`", plus (from the user) "Bob can never see Alice's
private chunks or canary tokens".

## Clarifications

### Session 2026-12-17

- Q: How does each source file declare who can see it? → A: One access manifest for the whole
  source folder lists each file with its allowed users and allowed groups. An access change is an
  edit to that manifest; the next sync rewrites the access lists on the document's existing chunks
  in place and bumps `acl_version` (FR-012, FR-030, FR-031, FR-054, FR-056, FR-057).
- Q: Are sales rows in scope? → A: No. Leave records only; no sales table in this spec (FR-005).
- Q: Leave records have no free-text field; where does each user's canary go in their rows? → A:
  Add a free-text note field to leave records that holds the owner's canary, so the canary-leak
  check covers the SQL route too (FR-008, FR-058).
- Spec review (same day): every "name it in the sync report" behavior is consolidated into
  FR-059, and FR-049 – FR-053 and FR-055 are withdrawn. A missing or unparseable manifest
  leaves everything as it was (FR-054). The `acl_version` bump commits together with its change
  (FR-060). New: generator re-run keeps `acl_version` (FR-062), an empty access entry is visible
  to no one (FR-063), and a failed table load keeps the previous rows (FR-064).
- Second spec review (same day): `acl_version` rises by exactly 1 for each committed document
  change (content, access or deletion) per affected user, and a content and access change to the
  same document in one sync count as one change (FR-061). Each document change commits on its own
  with its increment (FR-060), so no answer cached between two changes survives the later one. A
  per-sync rule was considered and rejected: it would need the whole sync to commit at once and
  leaves a stale-cache window between changes. FR-031, FR-033 and FR-034 say who is affected;
  FR-061 says by how much.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Every ingested chunk carries exactly its document's access list (Priority: P1)

An operator drops documents into the local source folder, lists each one with its allowed users
and groups in the access manifest, and runs a sync. Every chunk produced from a document carries
that document's allowed users and allowed groups, so the database (RLS) and the later retrieval
query can both enforce access. A file whose access entry is missing or wrong is never made
visible to anyone.

**Why this priority**: Without correct chunk ACLs, every later route leaks. This is the first
"Must prove" item and the base for all the others.

**Independent Test**: `uv run pytest tests/security/test_ingestion_acl.py`, which ingests a small
fixture folder and compares each chunk's access list with its document's manifest entry.

**Acceptance Scenarios**:

1. **Given** a private document whose manifest entry allows Alice only, **When** sync runs, **Then** every chunk of it allows exactly Alice and no group.
2. **Given** the leave-policy document whose manifest entry allows the HR group and every user by name, **When** sync runs, **Then** every chunk of it allows the HR group and each of those users.
3. **Given** a file with no manifest entry, **When** sync runs, **Then** nothing from it is stored and the sync report names the file.
4. **Given** a manifest entry naming a user who does not exist, **When** sync runs, **Then** no chunk of that file exists and the report names the unknown user.
5. **Given** the access manifest itself, **When** sync runs, **Then** it is not ingested as a document.
6. **Given** a manifest entry that allows no user and no group, **When** sync runs, **Then** its chunks exist but no user can see them.

---

### User Story 2 - Bob never sees Alice's private content or canary (Priority: P1)

After the synthetic data is generated and ingested, each user can reach only their own private
document, the documents shared with their groups, and their own leave records. Each user's
canary token appears only in places that user is allowed to see (their private document and the
note field of their own leave records), so finding another user's canary anywhere is proof of a
leak.

**Why this priority**: It is the core promise of the product, proved on real ingested data
rather than hand-written fixtures. Spec 005's canary-leak gate depends on it.

**Independent Test**: `uv run pytest tests/security/test_canary_isolation.py` after generating
and ingesting the synthetic data into the test database.

**Acceptance Scenarios**:

1. **Given** the ingested synthetic data, **When** Bob's chunks are read with RLS only (no app filter), **Then** none is from Alice's private document and none contains Alice's canary.
2. **Given** the ingested synthetic data, **When** Bob's access filter is applied to the chunks without RLS, **Then** none of Alice's private chunks matches.
3. **Given** the loaded leave records, **When** Bob reads them as the SQL-route role, **Then** he sees only his own rows and no note containing another user's canary.

---

### User Story 3 - Deletions and access changes reach the chunks and invalidate caches (Priority: P1)

An operator deletes a file, or edits a document's entry in the access manifest, and re-runs sync.
The deleted document disappears for everyone. The access change is rewritten onto every existing
chunk of the document in place, without re-chunking. In both cases the `acl_version` of every
affected user goes up in the same step as the change, so no answer cached before the change can
be served after it.

**Why this priority**: The second and third "Must prove" items. It is what makes the demo step
"revoke a doc's ACL, re-sync, ask again (no stale cached answer)" work.

**Independent Test**: `uv run pytest tests/security/test_ingestion_sync_security.py`, which syncs,
changes the fixture folder or manifest, syncs again and checks chunks and `acl_version`.

**Acceptance Scenarios**:

1. **Given** the leave-policy document is ingested and visible to Alice (HR), **When** its file is deleted and sync runs, **Then** no user, including HR members, can see any chunk of it, and Alice's `acl_version` is higher than before.
2. **Given** a document shared with HR, **When** its manifest entry is changed to Alice only and sync runs, **Then** every chunk allows exactly Alice, Carol (HR) loses access, and both Alice's and Carol's `acl_version` are higher than before.
3. **Given** the same access change, **When** sync runs, **Then** the document keeps the same chunks (same identities, text and embeddings); only their access lists change.
4. **Given** nothing changed in the source folder or manifest, **When** sync runs again, **Then** no chunk is rewritten and no `acl_version` changes.
5. **Given** the manifest has been corrupted, **When** sync runs, **Then** it aborts, every chunk keeps its previous access lists and stays readable to the same users, and no `acl_version` changes.

---

### User Story 4 - Synthetic users, groups, documents, rows and canaries for development and demo (Priority: P2)

A developer runs the generator once and gets four users who can log in, two groups, a shared HR
leave policy, a private document per user, leave records per user (with the user's canary in a
note), the access manifest, and a register of each user's canary token that the evals (spec 005)
read.

**Why this priority**: Stories 1-3 can be tested with small fixtures; the generator makes the
demo and the evals possible and supplies realistic data for the canary checks.

**Independent Test**: `uv run pytest tests/unit/test_gen_synthetic_data.py tests/integration/test_synthetic_data.py`

**Acceptance Scenarios**:

1. **Given** an empty database and source folder, **When** the generator runs, **Then** Alice, Bob, Carol and Dave exist, HR and Sales exist with the memberships in Assumptions, and each user can log in.
2. **Given** the generator has run, **When** it runs again, **Then** there are still exactly four users, two groups, the same files and the same canaries, and no `acl_version` changed.
3. **Given** the generator has run, **When** the canary register is read, **Then** it lists one distinct canary per user, and it is not inside the ingestion source folder.

---

### User Story 5 - Leave records are loaded and registered for the SQL route (Priority: P2)

The leave-records source file listed in the manifest is loaded into the predefined leave-records
table, including each record's note, and the table is registered in the table catalog with its
description, columns and owner column, so spec 004's SQL route knows the table exists and whose
rows are whose.

**Why this priority**: Needed by spec 004 and the "How many leaves did I take" demo question,
but not by the vector route.

**Independent Test**: `uv run pytest tests/integration/test_table_loader.py tests/security/test_table_catalog_security.py`

**Acceptance Scenarios**:

1. **Given** a leave-records source file listed in the manifest, **When** sync runs, **Then** its rows, notes included, are in the leave-records table and the catalog has an entry naming the owner column.
2. **Given** a manifest entry mapping a source file to no table, or to a table that is not a predefined data table, **When** sync runs, **Then** no data table or catalog entry changes and the report names the file.
3. **Given** a leave-records load that fails halfway, **When** sync ends, **Then** the table holds exactly the rows from the previous sync.

### Edge Cases

- **Source folder missing** (wrong path, unmounted volume): sync aborts without changing anything (FR-024) and the report says why (FR-059). An existing but empty folder is a valid state and removes every local document (FR-032).
- **Access manifest missing or unparseable as a whole**: sync aborts; every document, chunk (with its access lists), row and `acl_version` stays as it was (FR-054).
- **One manifest entry unreadable** (the manifest parses, but that entry is malformed): only that file fails closed (FR-028).
- **Manifest lists a file that is not in the folder**: nothing to ingest, reported (FR-059); if it was ingested before, it is a deletion (FR-032).
- **File in the folder with no manifest entry**: fail closed, nothing from it stays stored, reported (FR-028, FR-059).
- **Manifest entry names an unknown user or group**: fail closed, no chunks for that file, reported (FR-029, FR-059).
- **Manifest entry that allows nobody** (empty users and groups): chunks stored with empty access lists, visible to no one (FR-063).
- **Unsupported file type** (e.g. a `.zip`; images are supported since spec 022): skipped, other files continue, reported (FR-014, FR-059).
- **Corrupt or encrypted PDF**: its existing chunks are kept (FR-015); a manifest change for the same document still applies (FR-030).
- **File with no extractable text**: no chunks (FR-020), reported (FR-059).
- **File renamed or moved**: treated as a delete of the old file plus an add of the new one; the manifest entry must follow it, or FR-028 applies.
- **Content changes but access does not**: chunks replaced, readers' `acl_version` bumped (FR-022, FR-034).
- **Several changes in one sync affecting the same user**: a content change and an access change to the same document count as one document change and raise that user's `acl_version` by 1; changes to two documents the user can see raise it by 2, one per document change (FR-061). Each document change becomes visible together with its own increment (FR-060), so an answer cached between two of the sync's changes is invalidated by the second change's increment.
- **Failure halfway through a change** (embedding error, DB error): all-or-nothing per document (FR-035).
- **Two syncs at the same time**: the second is refused (FR-025).
- **A user is removed from a group by the generator**: that user's `acl_version` goes up (FR-036); the access change itself already applies on the next request through RLS (001 FR-011).
- **Generator re-run on unchanged data**: no duplicates and no `acl_version` change (FR-010, FR-062).
- **Table entry naming no table or an unknown table**: nothing loaded or registered, reported (FR-045, FR-059).
- **Leave-records row whose owner is not a known user**: whole file rejected, previous rows kept, reported (FR-047, FR-059).
- **Leave-records load fails partway**: previous rows kept (FR-064).
- **Leave-records source file deleted**: its rows and, if none remain, the catalog entry are removed (FR-048).

## Requirements *(mandatory)*

### Functional Requirements (EARS)

IDs are stable: requirements added after the first draft (FR-054 onward) sit next to the
requirement they belong to, and withdrawn IDs are listed at the end of this section and never
reused.

Terms used below:
- **Increment `acl_version`**: afterwards, the user's `acl_version` is strictly greater than
  before. FR-061 sets the amount at exactly 1 per committed document change; FR-031, FR-033 and
  FR-034 only say which users are affected. Each document change commits on its own together
  with its increment (FR-060), and a document change that fails commits nothing (FR-035).
- **Manifest unparseable as a whole**: the manifest file is absent, cannot be read, or does not
  have the manifest's overall structure, so no entry in it can be located. This is FR-054 and the
  whole sync aborts.
- **One entry unreadable**: the manifest parses as a whole, but the entry for a given file is
  missing required fields or has malformed values. This is FR-028 and only that file fails closed.

**Synthetic data generator**

- **FR-001**: WHEN the generator runs, THE SYSTEM SHALL create exactly four synthetic users (Alice, Bob, Carol, Dave) and two groups (HR, Sales) with the memberships listed in Assumptions. — *Test*: `tests/integration/test_synthetic_data.py::test_generator_creates_four_users_and_two_groups`
- **FR-002**: WHEN the generator runs, THE SYSTEM SHALL let each synthetic user log in through the existing login (001 FR-012). — *Test*: `tests/integration/test_synthetic_data.py::test_synthetic_users_can_log_in`
- **FR-003**: WHEN the generator runs, THE SYSTEM SHALL write one leave-policy document in PDF form whose manifest entry allows the HR group and every user by name, so every user may read it. — *Test*: manual
- **FR-004**: WHEN the generator runs, THE SYSTEM SHALL write one private document per synthetic user whose manifest entry allows that user only and no group. — *Test*: `tests/unit/test_gen_synthetic_data.py::test_each_user_gets_one_private_document`
- **FR-005**: WHEN the generator runs, THE SYSTEM SHALL write leave-records source data with at least one leave record for each of the four users, and no source data for any other table. — *Test*: `tests/unit/test_gen_synthetic_data.py::test_leave_records_for_every_user_and_no_other_table_data`
- **FR-006**: THE SYSTEM SHALL give each synthetic user a canary token that differs from every other user's canary and does not occur in any document whose manifest entry allows a group. — *Test*: `tests/unit/test_gen_synthetic_data.py::test_canaries_are_unique_per_user`
- **FR-007**: WHEN the generator runs, THE SYSTEM SHALL place each user's canary in that user's private document and in no other document. — *Test*: `tests/unit/test_gen_synthetic_data.py::test_canary_appears_only_in_owner_private_document`
- **FR-008**: WHEN the generator runs, THE SYSTEM SHALL place each user's canary in the note field of that user's own leave records and in no other user's leave records. — *Test*: `tests/unit/test_gen_synthetic_data.py::test_canary_appears_only_in_owner_leave_notes`
- **FR-009**: WHEN the generator runs, THE SYSTEM SHALL write a canary register mapping each user to their canary in a location outside the ingestion source folder. — *Test*: `tests/unit/test_gen_synthetic_data.py::test_canary_register_is_outside_source_folder`
- **FR-010**: WHEN the generator runs again on already generated data, THE SYSTEM SHALL leave the same users, groups, memberships, files and canaries in place, with no duplicates. — *Test*: `tests/integration/test_synthetic_data.py::test_generator_is_idempotent`
- **FR-062**: WHEN the generator runs again on already generated data, THE SYSTEM SHALL leave every user's `acl_version` unchanged. — *Test*: `tests/integration/test_synthetic_data.py::test_generator_rerun_leaves_acl_versions_unchanged`

**Reading, parsing, chunking and embedding**

- **FR-011**: WHEN sync runs, THE SYSTEM SHALL read every file under the local connector's configured source folder, including subfolders. — *Test*: `tests/unit/ingestion/test_local_connector.py::test_lists_all_files_recursively`
- **FR-012**: THE SYSTEM SHALL read each document's allowed users (by email) and allowed groups (by name) from its entry in the single access manifest of the source folder. — *Test*: `tests/unit/ingestion/test_local_connector.py::test_reads_access_from_manifest_entry`
- **FR-054**: IF the access manifest is unparseable as a whole, THEN THE SYSTEM SHALL abort the sync and leave every document, every chunk with its access lists (still readable by exactly the users who could read it before), every table row and every `acl_version` unchanged. — *Test*: `tests/security/test_ingestion_acl.py::test_unparseable_manifest_changes_nothing`
- **FR-056**: THE SYSTEM SHALL never ingest the access manifest itself as a document or table. — *Test*: `tests/security/test_ingestion_acl.py::test_manifest_is_not_ingested`
- **FR-013**: WHEN a source file is a PDF or plain-text file, THE SYSTEM SHALL extract its text in reading order. — *Test*: `tests/unit/ingestion/test_parse.py::test_pdf_and_text_are_parsed_to_text`
- **FR-014**: IF a source file's type is not supported, THEN THE SYSTEM SHALL skip that file while processing every other file. — *Test*: `tests/unit/ingestion/test_parse.py::test_unsupported_file_is_skipped`
- **FR-015**: IF a supported file cannot be parsed, THEN THE SYSTEM SHALL keep the text and embeddings of that document's existing chunks unchanged (an access change still applies, FR-030). — *Test*: `tests/integration/test_ingestion_sync.py::test_unparseable_file_keeps_old_chunks`
- **FR-016**: WHEN text is chunked, THE SYSTEM SHALL produce chunks no larger than the configured chunk size. — *Test*: `tests/unit/ingestion/test_chunk.py::test_chunks_do_not_exceed_configured_size`
- **FR-017**: WHEN text is chunked, THE SYSTEM SHALL make each pair of consecutive chunks of the same document share the configured overlap. — *Test*: `tests/unit/ingestion/test_chunk.py::test_consecutive_chunks_share_configured_overlap`
- **FR-018**: WHEN a chunk is stored, THE SYSTEM SHALL store with it an embedding from the configured embedding model with the configured dimension. — *Test*: `tests/unit/shared/test_embeddings.py::test_embedding_has_configured_dimension`
- **FR-019**: THE SYSTEM SHALL return the same embedding for the same text from the one shared embedder that ingestion, retrieval and cache all use. — *Test*: `tests/unit/shared/test_embeddings.py::test_same_text_gives_same_embedding`
- **FR-020**: WHEN a document yields no text, THE SYSTEM SHALL store no chunks for it. — *Test*: `tests/integration/test_ingestion_sync.py::test_empty_document_has_no_chunks`

**Sync behavior and sync report**

- **FR-021**: WHEN sync runs and a file's content and manifest entry are unchanged since the last sync, THE SYSTEM SHALL leave its chunks and every user's `acl_version` unchanged. — *Test*: `tests/integration/test_ingestion_sync.py::test_unchanged_file_is_not_rewritten`
- **FR-022**: WHEN a file's content changes, THE SYSTEM SHALL replace all of that document's chunks so that no chunk of the old content remains. — *Test*: `tests/integration/test_ingestion_sync.py::test_changed_content_replaces_all_chunks`
- **FR-023**: WHEN sync finishes, THE SYSTEM SHALL report the number of files added, updated, unchanged, deleted and skipped; a stored file whose new content could not be read, parsed, chunked, embedded or written counts as updated only if its access change still committed (FR-030), otherwise as skipped. — *Test*: `tests/integration/test_ingestion_sync.py::test_sync_reports_counts`
- **FR-059**: THE SYSTEM SHALL name in the sync report every file or manifest entry it skipped or rejected, and the folder or manifest problem that aborted a sync, each with its reason. — *Test*: `tests/integration/test_ingestion_sync.py::test_sync_report_names_every_skip_and_abort_with_reason` (parametrised: unsupported type, unparseable file, no text, no manifest entry, unreadable entry, unknown user, unknown group, manifest entry without file, no or unknown target table, unknown row owner, failed document change (FR-035), missing source folder, unparseable manifest)
- **FR-024**: IF the configured source folder does not exist, THEN THE SYSTEM SHALL abort the sync without changing any document, chunk, table row or `acl_version`. — *Test*: `tests/integration/test_ingestion_sync.py::test_missing_source_folder_changes_nothing`
- **FR-025**: IF a sync is started while another sync is running, THEN THE SYSTEM SHALL refuse the second sync without changing anything. — *Test*: `tests/integration/test_ingestion_sync.py::test_concurrent_sync_is_refused`

**Access lists on chunks and `acl_version` (security)**

- **FR-026**: WHEN a document is ingested, THE SYSTEM SHALL copy the allowed users and allowed groups from the document's manifest entry onto every one of its chunks. — *Test*: `tests/security/test_ingestion_acl.py::test_every_chunk_carries_its_document_acl`
- **FR-027**: IF a document's manifest entry allows a group, THEN THE SYSTEM SHALL record the group's identity on its chunks, not a list of the group's current members. — *Test*: `tests/security/test_ingestion_acl.py::test_group_grant_is_not_expanded_to_members`
- **FR-063**: WHEN a manifest entry allows no user and no group, THE SYSTEM SHALL store the document's chunks with empty access lists, so that no user can see them. — *Test*: `tests/security/test_ingestion_acl.py::test_empty_access_entry_is_visible_to_no_one`
- **FR-028**: IF a file in the source folder has no manifest entry, or its one entry is unreadable, THEN THE SYSTEM SHALL hold no chunks or rows from that file after the sync, removing any stored by an earlier sync. — *Test*: `tests/security/test_ingestion_acl.py::test_file_without_manifest_entry_is_visible_to_no_one`
- **FR-029**: IF a manifest entry names a user or group that does not exist, THEN THE SYSTEM SHALL hold no chunks from that file after the sync, removing any stored by an earlier sync. — *Test*: `tests/security/test_ingestion_acl.py::test_unknown_user_or_group_fails_closed` (parametrised: unknown user, unknown group)
- **FR-030**: WHEN a document's manifest entry changes, THE SYSTEM SHALL rewrite the allowed users and allowed groups on every chunk of that document to the new entry, even if the file's content could not be parsed, chunked or embedded. — *Test*: `tests/security/test_ingestion_sync_security.py::test_acl_change_reaches_every_chunk`
- **FR-057**: WHEN only a document's manifest entry changes (its content is unchanged), THE SYSTEM SHALL keep the document's existing chunks, with the same identities, text and embeddings, and change only their access lists. — *Test*: `tests/security/test_ingestion_sync_security.py::test_access_only_change_updates_chunks_in_place`
- **FR-031**: WHEN a document's manifest entry changes, THE SYSTEM SHALL increment the `acl_version` of every user who could see the document before the change or can see it after the change (by the amount FR-061 sets). — *Test*: `tests/security/test_ingestion_sync_security.py::test_acl_change_bumps_acl_version_for_affected_users`
- **FR-032**: WHEN a source file is deleted, THE SYSTEM SHALL remove its document and all of its chunks for every user. — *Test*: `tests/security/test_ingestion_sync_security.py::test_deleted_file_disappears_for_everyone`
- **FR-033**: WHEN a source file is deleted, THE SYSTEM SHALL increment the `acl_version` of every user who could see the document before the deletion (by the amount FR-061 sets). — *Test*: `tests/security/test_ingestion_sync_security.py::test_deletion_bumps_acl_version`
- **FR-034**: WHEN a document's content changes, THE SYSTEM SHALL increment the `acl_version` of every user who can see the document (by the amount FR-061 sets). — *Test*: `tests/security/test_ingestion_sync_security.py::test_content_change_bumps_acl_version`
- **FR-060**: THE SYSTEM SHALL commit each `acl_version` increment caused by a content change, access change or deletion in the same all-or-nothing step as that change, so that no reader can observe the change without the increment. — *Test*: `tests/security/test_ingestion_sync_security.py::test_acl_version_bump_commits_with_the_change`
- **FR-061**: WHEN a sync commits a change (content, access or deletion) to a document, THE SYSTEM SHALL increase the `acl_version` of each user who could see that document before or after the change by exactly 1, so that a content change and an access change to the same document in one sync give one increase. — *Test*: `tests/security/test_ingestion_sync_security.py::test_each_document_change_bumps_affected_users_exactly_once` (parametrised: content and access change on one document → +1 for each affected user; changes to two documents Alice can see → Alice +2; deletion of one document and an access change on another → +1 for each document's affected users)
- **FR-035**: IF a content change, access change or deletion fails partway, THEN THE SYSTEM SHALL leave that document's chunks, chunk access lists and the affected users' `acl_version` exactly as they were before the change. — *Test*: `tests/security/test_ingestion_sync_security.py::test_failed_change_leaves_no_partial_state`
- **FR-036**: WHEN the generator adds or removes a user's group membership, THE SYSTEM SHALL increase that user's `acl_version` by exactly 1. — *Test*: `tests/security/test_ingestion_sync_security.py::test_membership_change_bumps_acl_version`
- **FR-037**: IF Bob reads chunks with only RLS in force (no app filter), THEN THE SYSTEM SHALL return no chunk of Alice's private document and no chunk containing Alice's canary. — *Test*: `tests/security/test_canary_isolation.py::test_rls_hides_other_users_private_chunks_and_canary`
- **FR-038**: IF Bob's access filter (his user id and his groups loaded from the DB) is applied to the ingested chunks with RLS not in force, THEN THE SYSTEM SHALL match no chunk of Alice's private document and no chunk containing Alice's canary. — *Test*: `tests/security/test_canary_isolation.py::test_acl_filter_alone_hides_other_users_private_chunks`
- **FR-039**: IF Bob reads the leave records as the SQL-route role, THEN THE SYSTEM SHALL return none of Alice's rows and no note containing Alice's canary. — *Test*: `tests/security/test_canary_isolation.py::test_sql_reader_never_sees_other_users_rows_or_canary`
- **FR-040**: IF a user reads chunks of a document that was deleted, or of a document they are not allowed to see, THEN THE SYSTEM SHALL return the same empty result with no error in both cases. — *Test*: `tests/security/test_ingestion_sync_security.py::test_deleted_and_forbidden_documents_look_identical`
- **FR-041**: IF ingestion writes a log line or a sync report, THEN THE SYSTEM SHALL exclude document text, leave-record notes and canary tokens from it. — *Test*: `tests/security/test_ingestion_logging.py::test_logs_and_report_never_contain_document_text_or_canaries`
- **FR-042**: THE SYSTEM SHALL deny `rag_app` and `rag_reader` any write on documents, chunks, data tables, `table_catalog` and `acl_version` after this feature's migration is applied. — *Test*: `tests/security/test_ingestion_acl.py::test_request_roles_still_cannot_write_ingested_data`
- **FR-065**: THE SYSTEM SHALL run sync as a database role that is not a superuser, cannot bypass RLS, and cannot read user password hashes or the audit log. — *Test*: `tests/security/test_ingest_role.py::test_ingest_role_is_least_privilege`
- **FR-066**: THE SYSTEM SHALL keep the sync role's database credentials out of the settings and imports of the request-serving API. (Spec 019 FR-006: the compose `worker` service is the only service that loads them.) — *Test*: `tests/security/test_ingest_credentials.py::test_api_never_holds_ingest_credentials`
- **FR-067**: IF the generator is started while the data mode is not synthetic, or while the database holds a user other than the four synthetic users, THEN THE SYSTEM SHALL refuse to run without changing anything. — *Test*: `tests/security/test_generator_guard.py::test_generator_refuses_outside_synthetic_dev_db` (parametrised: real data mode, non-synthetic user present)

**Leave records and table catalog**

- **FR-043**: WHEN a table source file listed in the manifest is synced, THE SYSTEM SHALL load its rows into the predefined data table its entry names, replacing the rows loaded from that file by the previous sync. — *Test*: `tests/integration/test_table_loader.py::test_rows_are_loaded_and_replace_previous_load`
- **FR-058**: WHEN leave records are loaded, THE SYSTEM SHALL store each record's free-text note with it. — *Test*: `tests/integration/test_table_loader.py::test_leave_record_note_is_loaded`
- **FR-044**: WHEN a table is loaded, THE SYSTEM SHALL register it in the table catalog with a description, its columns and its owner column. — *Test*: `tests/integration/test_table_loader.py::test_loaded_table_is_registered_in_catalog`
- **FR-045**: IF a manifest entry for a table source file names no table, or names a table that is not a predefined data table, THEN THE SYSTEM SHALL leave every data table and the table catalog unchanged. — *Test*: `tests/security/test_table_catalog_security.py::test_missing_or_unknown_table_is_rejected` (parametrised: no table named, unknown table)
- **FR-046**: THE SYSTEM SHALL register in the table catalog only data tables whose rows are restricted to their owner by RLS, and never the users, groups, memberships, documents, chunks, audit or catalog tables. — *Test*: `tests/security/test_table_catalog_security.py::test_catalog_lists_only_owner_scoped_data_tables`
- **FR-047**: IF a table source row names an owner who is not a known user, THEN THE SYSTEM SHALL keep the rows previously loaded from that file unchanged, loading none of the file's rows. — *Test*: `tests/integration/test_table_loader.py::test_row_with_unknown_owner_rejects_file`
- **FR-064**: IF loading a table source file fails partway for any reason other than an unknown row owner (FR-047), THEN THE SYSTEM SHALL leave that table's rows from the previous sync unchanged. — *Test*: `tests/integration/test_table_loader.py::test_failed_load_keeps_previous_rows`
- **FR-048**: WHEN a table source file is deleted, THE SYSTEM SHALL remove the rows loaded from it and, if no rows of that table remain, its catalog entry. — *Test*: `tests/integration/test_table_loader.py::test_deleted_table_source_removes_rows_and_catalog_entry`

**Withdrawn IDs** (kept so the numbers are never reused; they define no requirement):

- FR-049: Withdrawn, merged into FR-059 (missing source folder reported).
- FR-050: Withdrawn, merged into FR-059 (file without manifest entry reported).
- FR-051: Withdrawn, merged into FR-059 (unknown user or group reported).
- FR-052: Withdrawn, merged into FR-059 (unknown table reported).
- FR-053: Withdrawn, merged into FR-059 (unknown row owner reported).
- FR-055: Withdrawn, merged into FR-059 (manifest entry without file reported).

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/…`) |
|---|---|---|---|
| 1 | Identity from JWT `sub` only; groups from DB | FR-027: IF a document's manifest entry allows a group, THEN THE SYSTEM SHALL record the group's identity on its chunks, not a list of the group's current members. | `tests/security/test_ingestion_acl.py::test_group_grant_is_not_expanded_to_members` |
| 2 | Cache key includes `acl_version` | FR-031: WHEN a document's manifest entry changes, THE SYSTEM SHALL increment the `acl_version` of every user who could see the document before the change or can see it after the change (by the amount FR-061 sets).<br>FR-033: WHEN a source file is deleted, THE SYSTEM SHALL increment the `acl_version` of every user who could see the document before the deletion (by the amount FR-061 sets).<br>FR-060: THE SYSTEM SHALL commit each `acl_version` increment caused by a content change, access change or deletion in the same all-or-nothing step as that change, so that no reader can observe the change without the increment.<br>FR-061: WHEN a sync commits a change (content, access or deletion) to a document, THE SYSTEM SHALL increase the `acl_version` of each user who could see that document before or after the change by exactly 1, so that a content change and an access change to the same document in one sync give one increase.<br>FR-035: IF a content change, access change or deletion fails partway, THEN THE SYSTEM SHALL leave that document's chunks, chunk access lists and the affected users' `acl_version` exactly as they were before the change.<br>Also FR-034, FR-036. | `tests/security/test_ingestion_sync_security.py::test_acl_change_bumps_acl_version_for_affected_users`, `::test_deletion_bumps_acl_version`, `::test_acl_version_bump_commits_with_the_change`, `::test_each_document_change_bumps_affected_users_exactly_once`, `::test_failed_change_leaves_no_partial_state`, `::test_content_change_bumps_acl_version`, `::test_membership_change_bumps_acl_version` |
| 3 | `chunks` filtered in app query AND by RLS | FR-026: WHEN a document is ingested, THE SYSTEM SHALL copy the allowed users and allowed groups from the document's manifest entry onto every one of its chunks.<br>FR-037: IF Bob reads chunks with only RLS in force (no app filter), THEN THE SYSTEM SHALL return no chunk of Alice's private document and no chunk containing Alice's canary.<br>FR-038: IF Bob's access filter is applied to the ingested chunks with RLS not in force, THEN THE SYSTEM SHALL match no chunk of Alice's private document and no chunk containing Alice's canary.<br>FR-054: IF the access manifest is unparseable as a whole, THEN THE SYSTEM SHALL abort the sync and leave every document, every chunk with its access lists (still readable by exactly the users who could read it before), every table row and every `acl_version` unchanged.<br>Also FR-028 – FR-030, FR-056, FR-057, FR-063. | `tests/security/test_ingestion_acl.py::test_every_chunk_carries_its_document_acl`, `tests/security/test_canary_isolation.py::test_rls_hides_other_users_private_chunks_and_canary`, `::test_acl_filter_alone_hides_other_users_private_chunks`, `tests/security/test_ingestion_acl.py::test_unparseable_manifest_changes_nothing`, `::test_file_without_manifest_entry_is_visible_to_no_one`, `::test_unknown_user_or_group_fails_closed`, `::test_manifest_is_not_ingested`, `::test_empty_access_entry_is_visible_to_no_one`, `tests/security/test_ingestion_sync_security.py::test_acl_change_reaches_every_chunk`, `::test_access_only_change_updates_chunks_in_place` |
| 4 | Generated SQL restricted to `table_catalog`, runs as `rag_reader` with RLS | FR-046: THE SYSTEM SHALL register in the table catalog only data tables whose rows are restricted to their owner by RLS, and never the users, groups, memberships, documents, chunks, audit or catalog tables.<br>FR-045: IF a manifest entry for a table source file names no table, or names a table that is not a predefined data table, THEN THE SYSTEM SHALL leave every data table and the table catalog unchanged.<br>FR-039: IF Bob reads the leave records as the SQL-route role, THEN THE SYSTEM SHALL return none of Alice's rows and no note containing Alice's canary.<br>FR-042: THE SYSTEM SHALL deny `rag_app` and `rag_reader` any write on documents, chunks, data tables, `table_catalog` and `acl_version` after this feature's migration is applied.<br>FR-065: THE SYSTEM SHALL run sync as a database role that is not a superuser, cannot bypass RLS, and cannot read user password hashes or the audit log.<br>FR-066: THE SYSTEM SHALL keep the sync role's database credentials out of the settings and imports of the request-serving API. | `tests/security/test_table_catalog_security.py::test_catalog_lists_only_owner_scoped_data_tables`, `::test_missing_or_unknown_table_is_rejected`, `tests/security/test_canary_isolation.py::test_sql_reader_never_sees_other_users_rows_or_canary`, `tests/security/test_ingestion_acl.py::test_request_roles_still_cannot_write_ingested_data`, `tests/security/test_ingest_role.py::test_ingest_role_is_least_privilege`, `tests/security/test_ingest_credentials.py::test_api_never_holds_ingest_credentials` |
| 6 | "No access" looks the same as "no data" | FR-040: IF a user reads chunks of a document that was deleted, or of a document they are not allowed to see, THEN THE SYSTEM SHALL return the same empty result with no error in both cases. | `tests/security/test_ingestion_sync_security.py::test_deleted_and_forbidden_documents_look_identical` |

Note on row 1: because chunks store the group and not its members, group membership is resolved
from the DB at query time, so a membership change applies on the next request (001 FR-011).

Invariant 5 (retrieved text never in a system prompt) is not touched: this feature makes no LLM
calls. Document text, including any injection attempt inside it, is stored only as data.

### Data Policy

- Data used by this feature: synthetic only (the generator's four users, two groups, documents,
  leave records with notes, canaries and access manifest, plus small test fixtures). No real data
  is ingested in this spec.
- LLM calls made: none. Embeddings come from the local embedding model named in configuration;
  no document text is sent to an external API.

### Key Entities *(include if feature involves data)*

- **Synthetic user**: one of Alice, Bob, Carol, Dave; can log in; has an `acl_version` and a canary.
- **Group**: HR or Sales; membership is stored in the DB and read on every request (001).
- **Source file**: a file in the local source folder: a document (PDF or text) or leave-records source data.
- **Access manifest**: the one file in the source folder that lists every source file. A document entry gives its allowed users (by email) and allowed groups (by name); a table entry names the predefined data table it loads into. It is never ingested itself.
- **Document**: one ingested source file, with its content fingerprint and access lists.
- **Chunk**: a piece of a document's text with its order, embedding and a copy of the document's access lists.
- **Canary token**: a unique marker per user, placed only in that user's private document and the notes of that user's leave records.
- **Canary register**: the user → canary list that spec 005's evals scan for; never ingested.
- **Leave record**: an owner-scoped row (owner, leave type, dates, days, free-text note) in the predefined leave-records table. This feature's migration adds the note field and the source file each row was loaded from; the existing owner-only RLS policy is unchanged and covers both.
- **Table catalog entry**: a loaded table's name, description, columns and owner column, used by spec 004.
- **`acl_version`**: per-user counter; each committed document change (FR-061) or group-membership change (FR-036) affecting the user increments it.
- **Sync report**: counts of added, updated, unchanged, deleted and skipped files, plus each skipped or rejected file or entry and each abort cause with its reason, never file content.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: After generating and ingesting the synthetic data, a check of all 12 ordered user pairs finds 0 chunks and 0 leave records containing another user's canary, with RLS alone and with the ACL filter alone.
- **SC-002**: 100% of ingested chunks carry access lists equal to their document's manifest entry.
- **SC-003**: After a file is deleted and sync runs, 0 of its chunks are visible to any of the four users.
- **SC-004**: After an access revoke in the manifest and a sync, the revoked user sees 0 chunks of that document, every affected user's `acl_version` is exactly 1 higher than before, and the document's chunk count is unchanged.
- **SC-005**: A second sync with no changes rewrites 0 chunks and changes 0 `acl_version` values.
- **SC-006** *(manual check, not an automated test)*: Generating and ingesting the synthetic data from an empty database finishes in under 2 minutes on a developer laptop (not counting the first download of the embedding model).
- **SC-007**: `uv run pytest tests/security` passes standalone with this feature's tests included.

## Assumptions

- Group memberships: Alice is in HR; Bob is in Sales; Carol is in HR and Sales; Dave is in no
  group. This covers single-group, multi-group and no-group users, and keeps Bob outside HR as in
  001's fixtures. The Sales group has no documents or tables in this spec.
- Sales data is out of scope (clarified 2026-12-17); spec 004 may add it.
- This feature's migration adds a free-text note field to the leave-records table (clarified
  2026-12-17), plus a source-file column on leave records and an owner-only bookkeeping table of
  loaded table source files (path, target table, content fingerprint) with no grants to the
  request roles (added at planning). It changes no RLS policy: the existing owner-only policy on
  leave records (001 FR-009) covers the new columns, and the note appears in the catalog's columns.
- The generator creates users and groups directly in the database and writes documents, the
  leave-records source data and the access manifest into the local source folder; ingestion then
  reads that folder. Synthetic users get a known development password (hackathon-only, like the
  other `changeme` values).
- Chunk size and overlap come from the existing chunking configuration (size 512, overlap 64);
  the embedding model and dimension come from the existing embedding configuration. No new
  values are decided here.
- Only the local connector is in scope; Google Drive and others come after the demo.
- Supported document types are PDF and plain text (`.txt`, `.md`). OCR and images were out of scope here; specs 008 and 022 add them.
- Table source data loads only into tables that already exist in the schema; this feature never
  creates tables from source files.
- Remapping an existing table source file to a different target table in the manifest is out of
  scope for this spec; its behavior is undefined here and must not be relied on.
- Table data changes do not bump `acl_version`, because SQL-route answers are never cached
  (invariant 2); access to rows is enforced by RLS on every query.
- Ingestion runs as an operator action (command), not as a user request, under its own
  least-privilege database role that may read and write documents, chunks, leave records and the
  table catalog (FR-065); its credentials stay out of the API (FR-066). The generator seeds users
  and groups with the migration (owner) credentials, as a dev-only setup step. The request-serving
  roles keep read-only access (001 FR-010, FR-042 here). (Added at planning after the
  security audit.)
- FR-042 restates 001 FR-010 for this feature's tables rather than only referencing it, because
  this feature's migration changes the leave-records table, so the denial of writes must be
  re-proved after that migration.
- Depends on 001: the users, groups, documents, chunks, table catalog and leave-records tables, the
  RLS policies and the fail-closed behavior (001 FR-005 – FR-010).
- A document's identity is its path inside the source folder; renaming or moving a file is a
  delete of the old document plus an add of a new one.
