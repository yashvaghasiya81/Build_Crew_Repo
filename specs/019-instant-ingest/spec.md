# Feature Specification: Instant ingestion of admin uploads

**Feature Branch**: `019-instant-ingest`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "When an admin uploads a file it is stored in Postgres; then ingestion should be triggered at
once (status in progress) and the embedding vectors stored in pgvector, as fast as possible. Run the ingestion worker as
its own Docker container (option A), so it is always running."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - An upload is ready in seconds (Priority: P1)

An admin uploads a document in Admin → Documents and chooses who may read it. The status moves from pending to
processing to ingested by itself within seconds (up to about a minute for a large or scanned PDF), and the chosen
readers can ask about it at once.

**Why this priority**: today an upload stays pending until someone runs the sync by hand.

**Independent Test**: alice uploads a small `.txt` for a group; within about 10 seconds the Documents tab shows
"ingested" without clicking Refresh, and a group member's answer cites it.

**Acceptance Scenarios**:

1. **Given** the worker container is running, **When** an admin uploads a file, **Then** processing starts within about
   a second and the status shows `processing`, then `ingested` (or `failed` with a reason code).
2. **Given** another sync is running, **When** an upload arrives, **Then** it is processed as soon as that sync ends,
   not at the next minute.
3. **Given** Redis or the worker is down, **When** an admin uploads, **Then** the upload is still accepted and is
   ingested once the worker is back (every-minute check).

### User Story 2 - The ingestion login stays out of the API (Priority: P1)

The ingestion database login (`rag_ingest`) is held only by the worker container. The API, Telegram bot and every other
service still never see it.

**Independent Test**: `tests/security/test_ingest_credentials.py` passes.

### Edge Cases

- The worker stops part-way through: uploads left `processing` are picked up again by the next sync.
- Two uploads in quick succession: both are ingested; a job that finds the lock taken retries every 3 s.
- Same file name uploaded twice: refused by the admin API as before (unique per tenant).

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: WHEN an admin's upload has been stored, THE API SHALL enqueue an upload-ingestion job for that admin's
  tenant at once; IF the job cannot be enqueued, THEN THE API SHALL still accept the upload, and the worker's
  every-minute upload check SHALL ingest it. — *Test*: live check `scripts/admin_smoke.py`
- **FR-002**: WHEN the worker receives an upload job for a tenant, THE SYSTEM SHALL sync only that tenant's uploads, with
  the existing ingestion pipeline (parse, chunk, local embedding, ACL from the chosen readers) as `rag_ingest`. —
  *Test*: live check `scripts/admin_smoke.py`
- **FR-003**: IF an upload job finds that tenant's upload sync already running, THEN THE worker SHALL retry the job every
  3 seconds for up to 2 minutes instead of dropping it. — *Test*: live check
- **FR-004**: WHILE an upload is being ingested, THE SYSTEM SHALL show its status as `processing`; WHEN the sync ends,
  THE SYSTEM SHALL set `ingested`, or `failed` with the reason code; IF a sync stops part-way, THEN the next sync SHALL
  take the `processing` uploads again. — *Test*: live check
- **FR-005**: WHEN the worker starts, THE SYSTEM SHALL load and warm the embedding model once and keep it loaded; THE
  worker container SHALL keep the model files in a Docker volume, so a rebuild does not download them again. — *Test*:
  live check (worker log `ingestion.worker_ready`)
- **FR-006**: THE SYSTEM SHALL run the ingestion worker as the compose service `worker`, restarted automatically, and
  SHALL give the ingestion credentials (`.env.ingest`) to that service only; no other compose service SHALL reference
  them. — *Test*: `tests/security/test_ingest_credentials.py::test_only_the_worker_service_holds_ingest_credentials`
- **FR-007**: THE worker container SHALL run only upload ingestion; the scheduled full sync of the local and cloud
  sources SHALL stay a host-run command. — *Test*: live check
- **FR-008**: WHILE any upload in the Documents tab is `pending` or `processing`, THE website SHALL refresh the list every
  2 seconds and stop when none is left. — *Test*: live check in the browser

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant | Requirements | Test |
|---|---|---|---|
| — | Ingestion credentials stay out of the request-serving API (spec 002 FR-066) | FR-006 | `test_ingest_credentials.py::test_only_the_worker_service_holds_ingest_credentials` |
| 3 | Chunk ACL in the app AND RLS | FR-002 (unchanged pipeline) | existing `tests/security/test_admin_security.py` |

### Data Policy

Uploaded text is embedded by the local model only. At question time retrieved pieces go to the free-tier models, so
uploads must be synthetic data while `DATA_MODE=synthetic`.

### Key Entities

- **Upload job**: an arq job `upload_sync` with one argument, the tenant id; carries no file content.
- **Upload status**: `pending` → `processing` → `ingested` | `failed`.

## Success Criteria *(mandatory)*

- A small text or PDF upload is `ingested` within 10 seconds of the upload, with no manual step.
- No compose service other than `worker` references the ingestion credentials.

## Assumptions

- One worker container is enough; it runs one job at a time.
- Google Drive / local full syncs stay host-run (the Drive key path in `.env.ingest` is a host path).
