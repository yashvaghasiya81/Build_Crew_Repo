"""Scheduled sync: an arq worker that runs `run_sync()` on a timer.

Spec 019: the compose service `worker` runs it with `INGEST_WORKER_UPLOADS_ONLY=1`, so admin
uploads are ingested as soon as the API enqueues their job. For the full scheduled sync too, run
it on the host, from the project folder, next to `.env.ingest`:

    uv run --env-file .env.ingest arq rag.ingestion.worker.WorkerSettings

It is an ingestion process: it reads the `rag_ingest` credentials from `.env.ingest`
through `IngestSettings`, exactly like `python -m rag.ingestion sync`, and never loads the
API's shared `Settings` (spec 002 FR-066). `worker` is the only compose service that holds
the ingest credentials (spec 019 FR-006).

Schedule: `sync.schedule` in `configs/rag_config.yaml` (`enabled`, `every_minutes`,
`run_at_startup`). Only the per-source counts are logged, never document text (FR-041).
Another sync holding the lock (e.g. one started by hand) makes this run skip, not fail.
"""

import asyncio
import os
import uuid
from typing import Any, ClassVar

import yaml
from arq import Retry, func
from arq.connections import RedisSettings
from arq.cron import CronJob, cron

from rag.ingestion import service
from rag.ingestion.base import SyncRefused
from rag.shared import get_embedder, get_logger
from rag.shared.settings import REPO_ROOT

RAG_CONFIG = REPO_ROOT / "configs" / "rag_config.yaml"

log = get_logger("rag.ingestion.worker")

RETRY_SECONDS = 3
RETRY_TRIES = 40


def _schedule() -> tuple[bool, int, bool]:
    with RAG_CONFIG.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    s = (config.get("sync") or {}).get("schedule") or {}
    every = int(s.get("every_minutes", 30))
    if every < 1 or every > 60 or 60 % every:
        raise ValueError("sync.schedule.every_minutes must divide 60 (e.g. 5, 10, 15, 30, 60)")
    return bool(s.get("enabled", True)), every, bool(s.get("run_at_startup", True))


async def scheduled_sync(ctx: dict[str, Any]) -> dict[str, Any]:
    """One sync of every enabled source; returns per-source counts."""
    try:
        reports = await asyncio.to_thread(service.run_sync)
    except SyncRefused:
        log.info("ingestion.scheduled_sync_skipped", reason="another sync is running")
        return {"skipped": True}
    except Exception as exc:  # noqa: BLE001 - only the class name may leave the process
        log.error("ingestion.scheduled_sync_failed", error_type=type(exc).__name__)
        return {"failed": type(exc).__name__}
    summary = {name: report.to_dict() for name, report in reports.items()}
    log.info("ingestion.scheduled_sync_done", sources=list(summary))
    return {"sources": list(summary)}


def _upload_sync_all() -> dict[str, Any]:
    done: dict[str, Any] = {}
    for slug in service.active_tenants():
        try:
            reports = service.run_sync(only=service.UPLOAD_SOURCE, tenant=slug)
            done[slug] = reports[service.UPLOAD_SOURCE].to_dict() if reports else {}
        except SyncRefused:
            done[slug] = {"skipped": True}
    return done


def _upload_sync_one(tenant_id: str) -> str | None:
    """Spec 019 FR-002: one tenant's uploads. Raises `SyncRefused` if its sync is running."""
    slug = service.tenant_slug(uuid.UUID(tenant_id))
    if slug is None:
        return None
    service.run_sync(only=service.UPLOAD_SOURCE, tenant=slug)
    return slug


async def upload_sync(ctx: dict[str, Any], tenant_id: str | None = None) -> dict[str, Any]:
    """Ingest admin-panel uploads (spec 017). With `tenant_id`: the job the API enqueues right
    after an upload (spec 019), for that tenant only. Without: the every-minute safety net
    over every active tenant."""
    if tenant_id is not None:
        try:
            slug = await asyncio.to_thread(_upload_sync_one, tenant_id)
        except SyncRefused:
            # FR-003: that tenant's upload sync is running; try again shortly, not next minute.
            raise Retry(defer=RETRY_SECONDS) from None
        except Exception as exc:  # noqa: BLE001 - only the class name may leave the process
            log.error("ingestion.upload_job_failed", error_type=type(exc).__name__)
            return {"failed": type(exc).__name__}
        log.info("ingestion.upload_job_done", tenant=slug)
        return {"tenant": slug}
    try:
        summary = await asyncio.to_thread(_upload_sync_all)
    except Exception as exc:  # noqa: BLE001 - only the class name may leave the process
        log.error("ingestion.upload_sync_failed", error_type=type(exc).__name__)
        return {"failed": type(exc).__name__}
    log.info("ingestion.upload_sync_done", tenants=list(summary))
    return {"tenants": list(summary)}


def _uploads_only() -> bool:
    # Spec 019 FR-007: the compose `worker` service ingests uploads only; the full sync of the
    # local and cloud sources stays a host-run command (the Drive key is a host path).
    return os.environ.get("INGEST_WORKER_UPLOADS_ONLY", "").strip().lower() in ("1", "true", "yes")


def _cron_jobs() -> list[CronJob]:
    uploads = cron(upload_sync, minute=set(range(60)), unique=True, timeout=600)
    if _uploads_only():
        return [uploads]
    enabled, every, at_startup = _schedule()
    if not enabled:
        return []
    return [
        cron(
            scheduled_sync,
            minute=set(range(0, 60, every)),
            run_at_startup=at_startup,
            unique=True,
            timeout=3600,
        ),
        uploads,
    ]


def _warm_up() -> None:
    get_embedder().embed(["warm up"])


async def startup(ctx: dict[str, Any]) -> None:
    """Spec 019 FR-005: load the embedding model once, before the first job needs it."""
    try:
        await asyncio.to_thread(_warm_up)
    except Exception as exc:  # noqa: BLE001 - the first job loads it instead
        log.warning("ingestion.worker_warm_up_failed", error_type=type(exc).__name__)
        return
    log.info("ingestion.worker_ready", uploads_only=_uploads_only())


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        scheduled_sync,
        # FR-003: retried every RETRY_SECONDS while busy, for up to about 2 minutes.
        func(upload_sync, max_tries=RETRY_TRIES, timeout=600),
    ]
    cron_jobs: ClassVar[list[CronJob]] = _cron_jobs()
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    max_jobs = 1  # one sync at a time (the sync's own DB lock is the hard guard)
