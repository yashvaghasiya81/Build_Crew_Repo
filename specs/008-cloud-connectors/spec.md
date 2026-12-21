# Feature Specification: Cloud Document Sources (Google Drive and OneDrive)

**Feature Branch**: `008-cloud-connectors`

**Created**: 2026-12-18

**Status**: Implemented

**Input**: User description: "Real document sources: Google Drive and OneDrive first. Each source's own sharing settings decide who may see each file. Unknown people fail closed. Parsers for DOCX, PPTX, XLSX, HTML and scanned PDFs. Source keys live only in the ingestion secrets file."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Google Drive documents answer questions for the people they are shared with (Priority: P1)

An administrator points the system at a Google Drive folder (in My Drive or a shared drive). Each file is indexed, and each file is visible only to the people and groups its Google sharing settings name. A signed-in employee who is named on a file can get a cited answer from it; an employee who is not named cannot, and gets the same response as for a question with no matching document.

**Why this priority**: Real client documents live in Google Drive, and the access rules come from the source. Without this the assistant cannot be used on real data.

**Independent Test**: Sync one Google Drive test folder with three files shared with three different people. Each person asks about their own file and gets a cited answer; none can get an answer from the other two.

**Acceptance Scenarios**:

1. **Given** a file shared with user A only, **When** the sync runs, **Then** user A gets a cited answer from it and user B gets the same "no data" response as for an unrelated question.
2. **Given** a file in a shared drive whose sharing names a group that exists in the application, **When** the sync runs, **Then** members of that group can get answers from the file.
3. **Given** a file in a folder that is shared with an outside email address that is not an application user, **When** the sync runs, **Then** the file is not indexed for anyone and the sync report lists the outside address.

---

### User Story 2 - OneDrive documents follow the same rules (Priority: P1)

An administrator points the system at a OneDrive for Business folder. Personal OneDrive accounts are deferred. The same access rules apply: each file is visible only to the people and groups its OneDrive sharing settings name, and files shared through "anyone with the link" or organization-wide links are not indexed.

**Why this priority**: OneDrive is the second source the client uses, and it must meet the same access rules before the assistant is used on real data.

**Independent Test**: Sync one OneDrive test folder with one file shared with a named user and one file shared through an "anyone with the link" link. The named user gets an answer from the first file; nobody gets an answer from the second.

**Acceptance Scenarios**:

1. **Given** a OneDrive file shared with a named application user, **When** the sync runs, **Then** that user gets a cited answer from it.
2. **Given** a OneDrive file shared through an "anyone with the link" link, **When** the sync runs, **Then** the file is not indexed and the sync report records it as not accessible to users.

---

### User Story 3 - Sources sync independently and renames do not duplicate documents (Priority: P2)

Each source is synced on its own. A sync of one source adds, updates or removes only that source's documents. A file renamed or moved inside its source is updated in place, not indexed a second time.

**Why this priority**: With two or more sources, a sync that deletes another source's documents would silently remove answers, and duplicates would give users the same content twice.

**Independent Test**: Index a Google Drive file and a OneDrive file. Sync only the Google Drive source after deleting its file: the OneDrive document is still there. Rename a OneDrive file and sync: the document count does not change.

**Acceptance Scenarios**:

1. **Given** documents from two sources, **When** one source is synced, **Then** the other source's documents are unchanged.
2. **Given** a synced file that is renamed in its source, **When** the sync runs, **Then** the existing document is updated and no second document is created.

---

### User Story 4 - Administrators see who must be added to the application (Priority: P2)

When a source file names an email address or group that does not exist in the application, the administrator sees each such name once in the sync report, so they can add the user or group and re-run the sync.

**Why this priority**: Fail-closed skipping is only usable if administrators can see what blocked a file.

**Independent Test**: Sync a folder with one file naming an unknown email and one group not in the application. The report lists both once each, and both files are skipped.

**Acceptance Scenarios**:

1. **Given** a file shared with an unknown email, **When** the sync runs, **Then** the file is skipped and the sync report lists that email once.
2. **Given** the missing user is then added to the application, **When** the sync runs again, **Then** the file is indexed.

---

### User Story 5 - More document formats and scanned PDFs (Priority: P3)

Users can ask questions about Word (DOCX), PowerPoint (PPTX), Excel (XLSX) and web page (HTML) files, and about scanned PDFs whose pages are images. Text is read on the company's own machine; no document text is sent to an outside service.

**Why this priority**: Real folders contain these formats, but the assistant already answers from PDF, text and Markdown files, so this extends coverage rather than enabling the feature.

**Independent Test**: Sync a folder with one sample of each format and one scanned PDF. Each one gives a cited answer to a question about its content.

**Acceptance Scenarios**:

1. **Given** a DOCX, PPTX, XLSX or HTML file, **When** the sync runs, **Then** its text is indexed and can be cited.
2. **Given** a scanned PDF with no text layer, **When** the sync runs, **Then** its text is recognised on the company's machine and indexed.

### Edge Cases

- A file named with a sharing setting that is not a user or group (for example a deleted account) is skipped with the same reason as an unknown user.
- A file that appears in two sources, for example shared to the same Google account as a OneDrive copy, is indexed once per source, and each copy has its own sharing settings.
- A source is unreachable or its credentials are refused: the sync reports that source as failed and leaves its existing documents unchanged, rather than deleting them.
- A file cannot be read or parsed: it is skipped and reported by reason code only, never with its contents or the parser's error text.
- A DOCX, PPTX or XLSX file that expands to an unreasonable size, or that contains an external entity reference, is rejected before its contents are processed.
- A file's sharing changes but its content does not: the access change applies without the file being read into the index again.
- A group in a source's sharing settings lists its members: the members are not copied; access follows only the group name matching an application group.
- A Google Drive shortcut or OneDrive link to a file outside the configured folder is not followed.
- A scanned PDF with a text layer and a few image pages: the text layer is used, and the images are not OCR'd unless the text layer is empty.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

**Sources and scope**

- **FR-001**: WHEN a sync runs, THE SYSTEM SHALL read only the sources enabled in the source configuration, one at a time. — *Test*: smoke (sync of two enabled sources)
- **FR-002**: WHEN a Google Drive source is configured with a folder, THE SYSTEM SHALL include files in that folder in My Drive and in shared drives. — *Test*: smoke
- **FR-003**: WHEN a OneDrive source is configured with a folder, THE SYSTEM SHALL include files in that folder in OneDrive for Business. Personal OneDrive is out of scope for this spec. — *Test*: smoke
- **FR-004**: WHEN a file is listed, THE SYSTEM SHALL identify it by the source's file identifier, so a rename or move updates the existing document. — *Test*: manual
- **FR-005**: WHEN a file is deleted from its source or moved out of the configured folder, THE SYSTEM SHALL remove its document from the index. — *Test*: smoke
- **FR-006**: IF a source is unreachable or its credentials are refused, THEN THE SYSTEM SHALL report that source as failed and leave its existing documents unchanged. — *Test*: smoke
- **FR-007**: WHEN a shortcut or link points to a file outside the configured folder, THE SYSTEM SHALL not index that file. — *Test*: manual

**Access from the source's sharing settings**

- **FR-008**: WHEN a file is synced, THE SYSTEM SHALL grant access to exactly the application users and groups that its sharing settings name, matching emails case-insensitively and groups by name. — *Test*: `tests/security/test_cloud_connectors_security.py::test_access_matches_sharing_settings_only`
- **FR-009**: IF a file is shared through an "anyone with the link", domain-wide or organization-wide link, THEN THE SYSTEM SHALL skip that file and report it, and grant access through that link to nobody. — *Test*: `tests/security/test_cloud_connectors_security.py::test_public_link_file_is_not_indexed`
- **FR-010**: IF a file is shared with an email or group that has no application user or group, THEN THE SYSTEM SHALL skip the whole file, index none of its text, and report that principal. — *Test*: `tests/security/test_cloud_connectors_security.py::test_unknown_principal_fails_closed`
- **FR-011**: IF a source lists members of a group, THEN THE SYSTEM SHALL ignore the members and use only the group name. — *Test*: `tests/security/test_cloud_connectors_security.py::test_group_members_from_source_ignored`
- **FR-012**: WHEN only a file's sharing changes, THE SYSTEM SHALL update its access without reading its content again, and SHALL change the access version so no cached answer is served under the old access. — *Test*: `tests/security/test_cloud_connectors_security.py::test_sharing_change_bumps_acl_version`
- **FR-013**: WHEN a sync runs for one source, THE SYSTEM SHALL change only documents of that source. — *Test*: `tests/security/test_cloud_connectors_security.py::test_sync_leaves_other_sources_untouched`

**Failures and reporting**

- **FR-014**: IF a file cannot be read or parsed, THEN THE SYSTEM SHALL skip it and report only a reason code, never its contents or an error message that could contain them. — *Test*: `tests/security/test_cloud_connectors_security.py::test_parse_failure_reports_code_only`
- **FR-015**: IF a DOCX, PPTX or XLSX file expands beyond the size or page limits, or contains an external entity reference, THEN THE SYSTEM SHALL reject it before processing its contents. — *Test*: `tests/security/test_cloud_connectors_security.py::test_hostile_office_file_rejected`
- **FR-016**: WHEN a sync finishes, THE SYSTEM SHALL list each unknown email or group name once in its report. — *Test*: smoke

**Formats**

- **FR-017**: WHEN a DOCX, PPTX, XLSX or HTML file is synced, THE SYSTEM SHALL extract its text for indexing. — *Test*: smoke
- **FR-018**: WHEN a PDF has no text layer, THE SYSTEM SHALL recognise its text by optical character recognition on the company's machine. — *Test*: manual
- **FR-019**: WHILE a file type is not supported, THE SYSTEM SHALL skip the file and report it as unsupported. — *Test*: smoke

**Credentials**

- **FR-020**: THE SYSTEM SHALL read each source's credentials only from the ingestion secrets file, and only in the sync process. — *Test*: `tests/security/test_cloud_connectors_security.py::test_credentials_absent_from_api_and_config`
- **FR-021**: THE SYSTEM SHALL request read-only access from each source and SHALL NOT write to any source. — *Test*: manual
- **FR-022**: IF a credential value would appear in configuration, a log line or the sync report, THEN THE SYSTEM SHALL omit it. — *Test*: `tests/security/test_cloud_connectors_security.py::test_credentials_absent_from_logs_and_report`

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/…`) |
|---|---|---|---|
| 1 | Identity from JWT `sub` only; groups from DB | IF a source lists group members, THEN THE SYSTEM SHALL ignore them and use only the group name (FR-011). | `test_cloud_connectors_security.py::test_group_members_from_source_ignored` |
| 2 | Cache key includes `acl_version`; SQL answers never cached | IF a file's sharing changes, THEN THE SYSTEM SHALL change the access version before any answer is served (FR-012). | `test_cloud_connectors_security.py::test_sharing_change_bumps_acl_version` |
| 3 | `chunks` filtered by ACL in app query AND by RLS | IF a file is shared with no application user, THEN THE SYSTEM SHALL index no chunk for anyone (FR-010); and a sync SHALL NOT alter another source's chunks (FR-013). | `test_cloud_connectors_security.py::test_access_matches_sharing_settings_only`, `test_unknown_principal_fails_closed`, `test_sync_leaves_other_sources_untouched` |
| 6 | "No access" looks the same as "no data" | IF a file is skipped for access reasons, THEN THE SYSTEM SHALL NOT let an end user distinguish it from a file that does not exist (FR-009, FR-010). | `test_cloud_connectors_security.py::test_public_link_file_is_not_indexed` |

Invariants 4 and 5 are not touched: this feature writes no SQL route data and sends no retrieved text to a prompt.

### Data Policy

- Data used by this feature: may include real data (client documents in Google Drive and OneDrive). Test runs use synthetic files.
- LLM calls made: none. Text is embedded by the existing local embedding model; optical character recognition runs on the company's machine (FR-018).

### Key Entities *(include if feature involves data)*

- **Source**: a configured location (Google Drive or OneDrive) with a folder, enabled flag and credentials held outside configuration.
- **Source file**: one file in a source, identified by its source file identifier. It maps to one document; renames update it.
- **Sharing grant**: one email or group name a source file names, with its kind. Matched to an application user or group, or reported as unknown.
- **Sync report**: per-run counts plus reason codes and unknown principal names. It never contains document text or credential values.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In a test set of 50 files shared with different people, each named person gets answers only from files shared with them (0 exceptions), and every other person gets the "no data" response for those files.
- **SC-002**: In a test set of files shared through "anyone with the link", domain-wide and organization-wide links, 100% are excluded from answers for every user.
- **SC-003**: Syncing one source changes zero documents belonging to another source, verified across at least two sources.
- **SC-004**: Renaming or moving 20 files in their source and syncing creates zero new documents.
- **SC-005**: At least 95% of a sample set of DOCX, PPTX, XLSX and HTML files and scanned PDFs produce text that can be cited in an answer.
- **SC-006**: A search of configuration files, sync reports and logs after a test run finds zero credential values.
- **SC-007**: An administrator can identify every blocked file and its unknown person or group from the sync report alone, without reading the logs.

## Assumptions

- The two sources in scope are Google Drive (My Drive and shared drives) and OneDrive (OneDrive for Business only; personal accounts are deferred until the client applies for them). S3 and SharePoint are a later spec.
- The request's "opendrive" means OneDrive.
- Sync runs on demand by an administrator, as today. Push-based, event-driven ingestion stays in the separate event-ingestion roadmap item.
- An outside-domain collaborator counts as an unknown person, so the whole file is skipped (fail closed). A file shared with an outside address that is not an application user is therefore never answered.
- Group membership is not copied from a source. Access by group follows only the group name matching an application group, and membership is managed in the application.
- Source credentials are read-only accounts created by the client's administrators; setting them up is outside this feature.
- Each source has its own credentials, and the sync process holds them only for its run.
- The existing local folder source keeps its manifest-based access rules and is not changed by this feature.
- Users and groups referenced by a source already exist in the application, or are added by an administrator before the sync that needs them.

## Dependencies

- Application users and groups must already exist in the application for the people named in the source's sharing settings (see FR-010, FR-016).
- The existing ingestion sync (spec 002) and the access-version mechanism it uses.
- Source credentials from the client's Google Workspace and Microsoft 365 administrators.
