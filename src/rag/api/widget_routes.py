"""Embeddable widget (spec 018): the public config and the chat frame.

Both answer one identical 403 for every failure (unknown key, inactive tenant, missing or wrong
Origin), so a caller can't tell which (invariant 6). The frame is served by the API, not as a
static file, so its `frame-ancestors` lists exactly that tenant's allowed websites.
"""

import html
import re
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request, Response, status

from rag.access import AccessService

NOT_AVAILABLE = "Widget not available."
# Allowed websites are normalized by the admin API; this re-check keeps a bad stored value out
# of a response header.
_ORIGIN = re.compile(r"^https?://[a-z0-9.-]+(:[0-9]{1,5})?$")


def _refused() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, NOT_AVAILABLE)


def build_widget_router(access: Callable[[Request], AccessService]) -> APIRouter:
    router = APIRouter(prefix="/widget", tags=["widget"])

    @router.get("/config")
    def widget_config(request: Request, key: str = "") -> dict[str, str]:
        tenant = access(request).widget_tenant(key)
        origin = request.headers.get("origin", "")
        if tenant is None or not origin or origin not in tenant.allowed_origins:
            raise _refused()
        return {"tenant": tenant.slug, "title": tenant.widget_title, "color": tenant.widget_color}

    @router.get("/frame")
    def widget_frame(request: Request, key: str = "") -> Response:
        tenant = access(request).widget_tenant(key)
        if tenant is None:
            raise _refused()
        ancestors = " ".join(o for o in tenant.allowed_origins if _ORIGIN.match(o)) or "'none'"
        csp = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            f"connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors {ancestors}"
        )
        title = html.escape(tenant.widget_title)
        body = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="/embed/embed.css">
</head>
<body data-tenant="{html.escape(tenant.slug)}" data-title="{title}" data-color="{html.escape(tenant.widget_color)}">
<div id="app"></div>
<script src="/embed/frame.js"></script>
</body>
</html>
"""
        return Response(
            body,
            media_type="text/html",
            headers={
                "Content-Security-Policy": csp,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )

    return router
