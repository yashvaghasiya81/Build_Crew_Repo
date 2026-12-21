"""`python -m rag.telegram` (dev, long polling) and `python -m rag.telegram set-webhook --url <url>`.

Polling needs no public URL (FR-017). Telegram errors back off, and the poll offset moves
past every update so none is handled twice.
"""

import argparse
import sys
import time

import httpx

from rag.shared import get_settings
from rag.telegram import BotDeps, build_deps, handle_update
from rag.telegram.telegram_api import TelegramError

_POLL_TIMEOUT_SECONDS = 30
_MAX_BACKOFF_SECONDS = 60


def run_polling(deps: BotDeps) -> None:
    offset = 0
    backoff = 1
    while True:
        try:
            updates = deps.telegram.get_updates(offset, _POLL_TIMEOUT_SECONDS)
        except TelegramError:
            deps.logger.warning("telegram_poll_failed", backoff_seconds=backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, _MAX_BACKOFF_SECONDS)
            continue
        backoff = 1
        for update in updates:
            offset = update.update_id + 1
            try:
                handle_update(update, deps)
            except TelegramError:
                deps.logger.warning("telegram_send_failed")
            except Exception as exc:  # noqa: BLE001 - one bad update must not stop the bot
                # Only the exception type is logged: messages may contain user text.
                deps.logger.error("telegram_update_failed", error_type=type(exc).__name__)


def set_webhook(url: str) -> None:
    settings = get_settings()
    if settings.telegram_bot_token is None or settings.telegram_webhook_secret is None:
        raise SystemExit("TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET must be set")
    token = settings.telegram_bot_token.get_secret_value()
    secret = settings.telegram_webhook_secret.get_secret_value()
    response = httpx.post(
        f"https://api.telegram.org/bot{token}/setWebhook",
        json={"url": url, "secret_token": secret, "allowed_updates": ["message"]},
        timeout=30.0,
    )
    if response.status_code != 200:
        # The body can echo the URL; print only the status.
        raise SystemExit(f"setWebhook failed with status {response.status_code}")
    print("webhook set")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag.telegram")
    sub = parser.add_subparsers(dest="command")
    hook = sub.add_parser("set-webhook", help="register the webhook URL with Telegram")
    hook.add_argument("--url", required=True)
    args = parser.parse_args(argv)
    if args.command == "set-webhook":
        set_webhook(args.url)
        return 0
    run_polling(build_deps(get_settings()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
