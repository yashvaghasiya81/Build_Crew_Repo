"""Embeddable widget (spec 018): only websites a tenant allowed get its widget, and every refusal
looks the same (invariant 6)."""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from rag.access import AccessService, InMemoryRevocationStore, LocalJWTProvider, SqlUserGroupStore
from rag.admin import Invalid, normalize_origin
from rag.api.main import create_app
from tests.conftest import CHAT_JWT_SECRET

ALLOWED = "https://intranet.customer.example"


@pytest.fixture
def widget(owner_engine: Engine) -> Iterator[tuple[TestClient, str, str]]:
    """A fresh active tenant with one allowed website, and a suspended tenant; their keys."""
    tag = uuid.uuid4().hex[:8]
    with owner_engine.begin() as conn:
        key = conn.execute(
            text(
                "INSERT INTO tenants (slug, name, allowed_origins) VALUES (:s, 'Widget Co', :o) "
                "RETURNING widget_key"
            ),
            {"s": f"w-{tag}", "o": [ALLOWED, 'https://x.example"; script-src *']},
        ).scalar_one()
        suspended = conn.execute(
            text(
                "INSERT INTO tenants (slug, name, allowed_origins, status) "
                "VALUES (:s, 'Gone Co', :o, 'suspended') RETURNING widget_key"
            ),
            {"s": f"g-{tag}", "o": [ALLOWED]},
        ).scalar_one()
    provider = LocalJWTProvider(
        CHAT_JWT_SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()
    )
    client = TestClient(create_app(AccessService(provider, SqlUserGroupStore(owner_engine))))
    yield client, key, suspended
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM tenants WHERE slug IN (:a, :b)"), {"a": f"w-{tag}", "b": f"g-{tag}"}
        )


@pytest.mark.spec("018", "FR-002")
def test_config_refused_unless_origin_allowed(widget: tuple[TestClient, str, str]) -> None:
    client, key, suspended = widget
    ok = client.get("/widget/config", params={"key": key}, headers={"Origin": ALLOWED})
    assert ok.status_code == 200
    assert set(ok.json()) == {"tenant", "title", "color"}

    refusals = [
        client.get("/widget/config", params={"key": key}),  # no Origin
        client.get(
            "/widget/config", params={"key": key}, headers={"Origin": "https://evil.example"}
        ),
        client.get(
            "/widget/config", params={"key": key}, headers={"Origin": ALLOWED + ".evil.example"}
        ),
        client.get("/widget/config", params={"key": "0" * 64}, headers={"Origin": ALLOWED}),
        client.get("/widget/config", params={"key": "not-a-key"}, headers={"Origin": ALLOWED}),
        client.get("/widget/config", params={"key": suspended}, headers={"Origin": ALLOWED}),
    ]
    first = refusals[0]
    assert first.status_code == 403
    for r in refusals:
        assert (r.status_code, r.content) == (first.status_code, first.content)


@pytest.mark.spec("018", "FR-003")
def test_frame_only_on_allowed_sites(widget: tuple[TestClient, str, str]) -> None:
    client, key, suspended = widget
    frame = client.get("/widget/frame", params={"key": key})
    assert frame.status_code == 200
    csp = frame.headers["content-security-policy"]
    ancestors = csp.split("frame-ancestors", 1)[1].strip().split()
    # Exactly the allowed website; the malformed stored value is dropped, not passed through.
    assert ancestors == [ALLOWED]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert "<script>" not in frame.text  # no inline script: only /embed/frame.js
    unknown = client.get("/widget/frame", params={"key": "0" * 64})
    gone = client.get("/widget/frame", params={"key": suspended})
    assert unknown.status_code == gone.status_code == 403
    assert unknown.content == gone.content


@pytest.mark.spec("017", "FR-009")
def test_plain_http_websites_only_on_the_local_network() -> None:
    """Plain http can be altered on the way, so no internet website may be allowed over it."""
    for site in (
        "http://localhost:8101",
        "http://192.168.1.12:8102",
        "http://10.0.0.5",
        "http://172.16.0.9:3000",
        "https://www.customer.example",
    ):
        assert normalize_origin(site + "/") == site
    for site in (
        "http://www.customer.example",
        "http://8.8.8.8",
        "http://172.32.0.1",
        "http://192.168.1.12.evil.example",
        "http://192.168.1.12@evil.example",
        "http://0.0.0.0",
        "http://169.254.169.254",
        "http://*",
    ):
        with pytest.raises(Invalid):
            normalize_origin(site)
