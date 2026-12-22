"""API gateway (spec 009): the Nginx config routes and limits, and never touches identity.

Static checks of `nginx/nginx.conf` and `docker-compose.yml`; the live checks are in
specs/009-api-gateway/plan.md "How to verify".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
NGINX_CONF = (REPO_ROOT / "nginx" / "nginx.conf").read_text(encoding="utf-8")
COMPOSE = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))

# The only headers the gateway may set towards the backends.
FORWARDING_HEADERS = {
    "host",
    "x-real-ip",
    "x-forwarded-for",
    "x-forwarded-proto",
    "upgrade",
    "connection",
}


# The gateway's only ports open to other machines: the website and CubexHR (FR-013), and HTTPS
# (spec 016 FR-010; port 80 now only redirects there).
PUBLIC_ENTRANCES = {"80:80", "443:443", "5174:5174"}


def _directives(conf: str) -> list[str]:
    """Config lines with comments removed."""
    lines = (line.split("#", 1)[0].strip() for line in conf.splitlines())
    return [line for line in lines if line]


def _location(conf: str, path: str) -> str:
    match = re.search(rf"location\s+(?:=\s+)?{re.escape(path)}\s*\{{(.*?)\}}", conf, re.DOTALL)
    assert match, f"no location {path}"
    return match.group(1)


@pytest.mark.spec("009", "FR-001")
def test_gateway_routes_and_limits() -> None:
    """Smoke: /api/ strips the prefix to the API, / goes to the widget, the webhook is
    routed, and the limits and headers are set (FR-001–FR-007)."""
    api = _location(NGINX_CONF, "/api/")
    assert "api:8000" in api
    assert re.search(r"rewrite\s+\^/api/\(\.\*\)\$\s+/\$1\s+break;", api)
    assert re.search(r"limit_req\s+zone=api\s+burst=20", api)
    assert "web:5173" in _location(NGINX_CONF, "/")
    assert "telegram-webhook:8080" in _location(NGINX_CONF, "/telegram/webhook")

    lines = _directives(NGINX_CONF)
    assert "server_tokens off;" in lines
    assert "client_max_body_size 1m;" in lines
    assert "proxy_read_timeout 120s;" in lines
    assert any(
        re.match(r"limit_req_zone \$binary_remote_addr zone=api:\d+m rate=10r/s;", ln)
        for ln in lines
    )
    assert 'add_header X-Content-Type-Options "nosniff" always;' in lines
    assert 'add_header X-Frame-Options "SAMEORIGIN" always;' in lines
    # Names resolve at request time, so the gateway starts when the webhook is down (FR-003).
    assert any(ln.startswith("resolver 127.0.0.11") for ln in lines)

    gateway = COMPOSE["services"]["gateway"]
    assert "80:80" in gateway["ports"]
    assert "./nginx/nginx.conf:/etc/nginx/nginx.conf:ro" in gateway["volumes"]


@pytest.mark.spec("009", "FR-009")
def test_gateway_adds_no_identity_headers() -> None:
    """Invariant 1: the gateway sets only forwarding headers, never an identity header, and
    leaves Authorization untouched; no location overrides them (an override would drop them)."""
    set_headers = re.findall(r"proxy_set_header\s+(\S+)", "\n".join(_directives(NGINX_CONF)))
    assert set_headers, "gateway sets no forwarding headers"
    # The one other header opens the operator's status page (spec 021 FR-008). It names no user
    # and is set in a single place, on the port that only this PC can reach.
    assert {h.lower() for h in set_headers} <= FORWARDING_HEADERS | {"x-ops-page"}
    assert [h.lower() for h in set_headers].count("x-ops-page") == 1
    assert "X-Ops-Page" in _location(NGINX_CONF, "/models/status.json")
    assert "127.0.0.1:7880:8081" in COMPOSE["services"]["gateway"]["ports"]
    assert NGINX_CONF.index("listen 8081") < NGINX_CONF.index("X-Ops-Page")
    assert "authorization" not in {h.lower() for h in set_headers}
    assert "proxy_hide_header" not in NGINX_CONF
    for path in ("/api/", "/", "/telegram/webhook"):
        assert "proxy_set_header" not in _location(NGINX_CONF, path)


@pytest.mark.spec("009", "FR-011")
def test_backend_ports_are_host_only() -> None:
    """Phase 2: the widget and webhook are published on the host loopback only and the API not at
    all, so other machines reach them only through the gateway (FR-011)."""
    assert not COMPOSE["services"]["api"].get("ports"), "api must publish no port"
    for service in ("api", "web", "telegram-webhook"):
        for port in COMPOSE["services"][service].get("ports", []):
            assert str(port).startswith("127.0.0.1:"), (
                f"{service} publishes {port} on all interfaces"
            )


@pytest.mark.spec("009", "FR-012")
def test_traffic_dashboard_is_host_only_and_logs_no_query_or_body() -> None:
    """GoAccess only reads a log of method, path (no query string), status and timing, and its
    page and WebSocket are published on the host loopback only (FR-012)."""
    fmt = re.search(r"log_format goaccess '([^']*)'", NGINX_CONF)
    assert fmt, "the goaccess log format is missing"
    for leak in ("$request_uri", "$query_string", "$args", "$request_body", "$http_"):
        assert leak not in fmt.group(1), f"the dashboard log must not hold {leak}"
    goaccess = COMPOSE["services"]["goaccess"]
    for port in goaccess.get("ports", []) + COMPOSE["services"]["gateway"].get("ports", []):
        if str(port) not in PUBLIC_ENTRANCES:
            assert str(port).startswith("127.0.0.1:"), f"{port} is published on all interfaces"
    assert any(str(v).endswith(":/var/log/gateway:ro") for v in goaccess["volumes"]), (
        "GoAccess must read the gateway log read-only"
    )


@pytest.mark.spec("009", "FR-013")
def test_hrms_entrance_serves_api_on_the_same_origin_and_widget_has_no_port() -> None:
    """CubexHR goes through the gateway's :5174 entrance, which routes /api/ to the API (prefix
    removed) and everything else to the widget; the widget container publishes no port (FR-013)."""
    block = NGINX_CONF.split("listen 5174;", 1)[1].split("server {", 1)[0]
    assert "location /api/" in block and "api:8000" in block
    assert "rewrite ^/api/(.*)$ /$1 break;" in block
    assert "limit_req zone=api" in block
    assert "widget:5174" in block
    assert not COMPOSE["services"]["widget"].get("ports"), "widget must publish no port"
    assert "Authorization" not in block, "the gateway must not set identity headers"
