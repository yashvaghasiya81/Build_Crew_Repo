"""Smoke (spec 018 FR-008): the deep health check says ok / failing per dependency, nothing more."""

import pytest
from fastapi.testclient import TestClient

from rag.access import (
    AccessService,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
)
from rag.api.main import create_app
from tests.conftest import CHAT_JWT_SECRET


def _app(checks: dict[str, object]) -> TestClient:
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    return TestClient(
        create_app(AccessService(provider, InMemoryUserGroupStore()), health_checks=checks)
    )  # type: ignore[arg-type]


@pytest.mark.spec("018", "FR-008")
def test_deep_health_reports_only_ok_or_failing() -> None:
    ok = _app({"database": lambda: 1, "redis": lambda: True}).get("/healthz/deep")
    assert (ok.status_code, ok.json()) == (200, {"database": "ok", "redis": "ok"})

    def broken() -> None:
        raise ConnectionError("password=hunter2 host=10.0.0.5")

    bad = _app({"database": broken, "redis": lambda: True}).get("/healthz/deep")
    assert (bad.status_code, bad.json()) == (503, {"database": "failing", "redis": "ok"})
    assert "hunter2" not in bad.text and "10.0.0.5" not in bad.text
