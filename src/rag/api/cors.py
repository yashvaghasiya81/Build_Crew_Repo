"""Tenant-aware CORS (spec 017 FR-011).

A browser may call the API cross-origin from the configured development origins
(`WIDGET_ORIGIN`) or from any website an active tenant allowed (`tenants.allowed_origins`).
The tenant list is reloaded when it is older than `ttl` seconds; if a reload fails the last good
list is kept, so a database hiccup never opens CORS to everyone, and never closes it to all.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Sequence

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp

from rag.shared import get_logger

log = get_logger("rag.api.cors")


class TenantCORSMiddleware(CORSMiddleware):
    def __init__(
        self,
        app: ASGIApp,
        static_origins: Iterable[str],
        origin_loader: Callable[[], Iterable[str]] | None = None,
        ttl: float = 60.0,
        allow_methods: Sequence[str] = ("GET",),
        allow_headers: Sequence[str] = (),
        allow_credentials: bool = False,
    ) -> None:
        super().__init__(
            app,
            allow_origins=list(static_origins),
            allow_methods=allow_methods,
            allow_headers=allow_headers,
            allow_credentials=allow_credentials,
        )
        self._loader = origin_loader
        self._ttl = ttl
        self._dynamic: frozenset[str] = frozenset()
        self._loaded_at = float("-inf")

    def _tenant_origins(self) -> frozenset[str]:
        now = time.monotonic()
        if self._loader is not None and now - self._loaded_at >= self._ttl:
            self._loaded_at = now
            try:
                self._dynamic = frozenset(o for o in self._loader() if o and o != "*")
            except Exception as exc:  # noqa: BLE001 - keep the last good list
                log.warning("cors.reload_failed", error=type(exc).__name__)
        return self._dynamic

    def is_allowed_origin(self, origin: str) -> bool:
        if super().is_allowed_origin(origin):
            return True
        return origin in self._tenant_origins()
