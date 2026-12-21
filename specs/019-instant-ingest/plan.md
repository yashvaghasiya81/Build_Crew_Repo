# Implementation Plan: Instant ingestion of admin uploads

**Branch**: `019-instant-ingest` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

The API enqueues an arq job (`upload_sync`, tenant id) right after it stores an upload. A new compose service `worker`
runs the existing arq worker in uploads-only mode with the model loaded and warmed at startup; it marks the tenant's
uploads `processing`, runs the existing upload sync for that tenant only, then marks them `ingested` / `failed`. The
Admin page polls while anything is in flight. Only the worker service loads `.env.ingest`.

## Technical Context

**Language/Version**: Python 3.12, TypeScript (React)
**Primary Dependencies**: arq (already used), FastAPI
**Storage**: Postgres (migration 0012: status `processing`)
**Testing**: light mode: `tests/security/test_ingest_credentials.py`; live `scripts/admin_smoke.py`

## Constitution Check

| Principle | Status |
|---|---|
| Spec-driven, EARS, 3 files | Pass |
| Ingest credentials out of the API | Pass: only `worker` loads `.env.ingest` (FR-006) |
| Light testing | Pass |

## Decisions

- **Trigger = arq job through Redis**, not Postgres NOTIFY: the worker already is an arq worker, and Redis is already
  in every service. The job carries only the tenant id, so a forged job can only make a tenant re-sync its own uploads.
- **Enqueue never fails the upload** (FR-001): errors are logged by class name; the every-minute cron is the safety net.
- **Busy → `Retry(defer=3)`** with `max_tries=40` (2 min) (FR-003).
- **Model warm-up in `on_startup`** (FR-005): `get_embedder()` is `lru_cache`d, so one load serves every job. The
  CLI sync loads it each run, which is the 10–30 s we save. Volume `hf_cache` at `/root/.cache/huggingface`.
- **Database host in the container**: `.env.ingest` points at `localhost`; the worker sets `INGEST_DB_HOST=postgres`
  and `IngestSettings.database_url()` swaps the host. The password is never written anywhere new.
- **Uploads only in the container** (`INGEST_WORKER_UPLOADS_ONLY=1`, FR-007): the full sync needs the host Drive key.

## Data model

Migration `0012_upload_processing`: `document_uploads.status` CHECK becomes
`('pending', 'processing', 'ingested', 'failed')`. Downgrade maps `processing` back to `pending`.

## Interfaces

- `rag.api.upload_jobs.UploadJobs(redis_url).notify(tenant_id)`: enqueue `upload_sync(tenant_id=str)`; never raises.
- `rag.ingestion.worker.upload_sync(ctx, tenant_id: str | None = None)`: one tenant, or all tenants (cron).
- `rag.ingestion.service.tenant_slug(tenant_id)`; `IngestSettings.database_url()`.
- `UploadConnector.load()` marks this tenant's `pending`/`processing` rows `processing`; `mark_results` sets the
  outcome for those rows.

## How to verify

1. `uv run pytest tests/security/test_ingest_credentials.py -q`.
2. `docker compose up -d --build worker api web`; `docker compose logs worker` shows `ingestion.worker_ready`.
3. Upload a `.txt` in Admin → Documents: the status shows processing then ingested within ~10 s without Refresh.
4. `uv run --env-file .env python scripts/admin_smoke.py --insecure` passes.
