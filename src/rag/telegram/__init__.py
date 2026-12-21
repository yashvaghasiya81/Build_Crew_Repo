"""Telegram channel (spec 006): the bot's public API. Other modules import only from here.

`build_deps(settings)` wires the real pieces and refuses to start when DATA_MODE=real (FR-013).
"""

import httpx
import redis

from rag.shared import Settings, enforce_channel_policy, get_logger
from rag.telegram.api_client import HttpApiClient
from rag.telegram.redis_links import RedisLinkStore
from rag.telegram.service import BotDeps, handle_update
from rag.telegram.telegram_api import TelegramBotApi

__all__ = ["BotDeps", "build_deps", "handle_update"]


def build_deps(settings: Settings) -> BotDeps:
    enforce_channel_policy(settings.data_mode, "telegram")
    if settings.telegram_bot_token is None or settings.telegram_bot_secret is None:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_BOT_SECRET must be set")
    api_http = httpx.Client(base_url=settings.api_base_url, timeout=30.0)
    telegram_http = httpx.Client(timeout=45.0)  # long polling waits up to 30 s on Telegram's side
    return BotDeps(
        api=HttpApiClient(api_http, settings.telegram_bot_secret.get_secret_value()),
        links=RedisLinkStore(redis.Redis.from_url(settings.redis_url)),
        telegram=TelegramBotApi(settings.telegram_bot_token.get_secret_value(), telegram_http),
        logger=get_logger("rag.telegram"),
    )
