"""Start ingesting an admin upload at once (spec 019 FR-001).

After the admin API has stored an upload, `notify` enqueues the ingestion worker's arq job
`upload_sync` for the admin's tenant. The job carries only the tenant id, never file content or
credentials: the worker reads the upload from the database itself as `rag_ingest`, so the API
still holds no ingestion credentials (spec 002 FR-066). Enqueueing never fails an upload: on any
error the worker's every-minute check ingests it instead.
"""

import uuid
from typing import Any

from rag.shared import get_logger

log = get_logger("rag.api.upload_jobs")

JOB = "upload_sync"


class UploadJobs:
    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._pool: Any = None

    async def notify(self, tenant_id: uuid.UUID) -> None:
        try:
            if self._pool is None:
                from arq import create_pool
                from arq.connections import RedisSettings

                settings = RedisSettings.from_dsn(self._redis_url)
                settings.conn_timeout = 2
                settings.conn_retries = 0
                self._pool = await create_pool(settings)
            await self._pool.enqueue_job(JOB, tenant_id=str(tenant_id))
        except Exception as exc:  # noqa: BLE001 - the every-minute check is the fallback
            self._pool = None
            log.warning("upload_jobs.enqueue_failed", error_type=type(exc).__name__)
