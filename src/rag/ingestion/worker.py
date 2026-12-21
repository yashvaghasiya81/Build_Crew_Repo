"""Scheduled sync: an arq worker that runs `run_sync()` on a timer.

Run it on the host, from the project folder, next to `.env.ingest`:

    uv run arq rag.ingestion.worker.WorkerSettings

It is an ingestion process: it reads the `rag_ingest` credentials from `.env.ingest`
through `IngestSettings`, exactly like `python -m rag.ingestion sync`, and never loads the
API's shared `Settings` (spec 002 FR-066). That is why it is not a compose service: no
compose service may hold the ingest credentials.

Schedule: `sync.schedule` in `configs/rag_config.yaml` (`enabled`, `every_minutes`,
`run_at_startup`). Only the per-source counts are logged, never document text (FR-041).
Another sync holding the lock (e.g. one started by hand) makes this run skip, not fail.
"""

import asyncio
import os
from typing import Any, ClassVar

import yaml
from arq.connections import RedisSettings
from arq.cron import CronJob, cron

from rag.ingestion import service
from rag.ingestion.base import SyncRefused
from rag.shared import get_logger
from rag.shared.settings import REPO_ROOT

RAG_CONFIG = REPO_ROOT / "configs" / "rag_config.yaml"

log = get_logger("rag.ingestion.worker")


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


async def upload_sync(ctx: dict[str, Any]) -> dict[str, Any]:
    """Spec 017: ingest the admin-panel uploads of every active tenant, every minute."""
    try:
        summary = await asyncio.to_thread(_upload_sync_all)
    except Exception as exc:  # noqa: BLE001 - only the class name may leave the process
        log.error("ingestion.upload_sync_failed", error_type=type(exc).__name__)
        return {"failed": type(exc).__name__}
    log.info("ingestion.upload_sync_done", tenants=list(summary))
    return {"tenants": list(summary)}


def _cron_jobs() -> list[CronJob]:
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
        cron(upload_sync, minute=set(range(60)), unique=True, timeout=600),
    ]


class WorkerSettings:
    functions: ClassVar[list[Any]] = [scheduled_sync, upload_sync]
    cron_jobs: ClassVar[list[CronJob]] = _cron_jobs()
    redis_settings = RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    max_jobs = 1  # one sync at a time (the sync's own DB lock is the hard guard)
