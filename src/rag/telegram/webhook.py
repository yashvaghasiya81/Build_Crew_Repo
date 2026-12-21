"""Webhook for production (spec 006 FR-016). Its own ASGI process: `uvicorn rag.telegram.webhook:app`.

Telegram sends each update with the secret token we registered in `set-webhook`. Any other
request gets 401. The same `handle_update` runs as in polling.
"""

import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Body, FastAPI, Header, HTTPException, status

from rag.shared import configure_logging, get_settings
from rag.telegram import BotDeps, build_deps, handle_update
from rag.telegram.telegram_api import parse_update

_SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings = get_settings()
    # build_deps refuses to start when DATA_MODE=real (FR-013).
    app.state.deps = build_deps(settings)
    secret = settings.telegram_webhook_secret
    app.state.webhook_secret = secret.get_secret_value() if secret else None
    yield


app = FastAPI(title="Build_Crew Telegram webhook", lifespan=_lifespan)


@app.post("/telegram/webhook")
def telegram_webhook(
    update: Annotated[dict[str, Any], Body()],
    secret_token: Annotated[str | None, Header(alias=_SECRET_HEADER)] = None,
) -> dict[str, bool]:
    expected: str | None = app.state.webhook_secret
    if (
        not expected
        or not secret_token
        or not hmac.compare_digest(secret_token.encode("utf-8"), expected.encode("utf-8"))
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    deps: BotDeps = app.state.deps
    handle_update(parse_update(update), deps)
    return {"ok": True}
