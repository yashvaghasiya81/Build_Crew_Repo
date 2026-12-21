"""Telegram Bot API over httpx: long polling and plain-text sends (spec 006 FR-007, FR-008).

Errors are re-raised as `TelegramError` with no message from httpx: those messages contain the
request URL, and the URL contains the bot token.
"""

from typing import Any

import httpx

from rag.telegram.base import Update

TELEGRAM_MESSAGE_LIMIT = 4096
_API = "https://api.telegram.org"


class TelegramError(Exception):
    """Telegram could not be reached or refused the call. The message is fixed and safe to log."""


def split_message(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    """Split a reply into parts of at most `limit` characters, in order. Prefers a newline
    as the cut point; cuts inside a word only when there is no newline to use."""
    parts: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    if rest:
        parts.append(rest)
    return parts


def parse_update(raw: dict[str, Any]) -> Update:
    """A Telegram update as `Update`. Every update keeps its id, so the poll offset always
    moves on. Updates with no usable chat (edits, channel posts) get an empty chat type and
    are ignored by the handler."""
    raw_message = raw.get("message")
    message: dict[str, Any] = raw_message if isinstance(raw_message, dict) else {}
    chat = message.get("chat")
    if not isinstance(chat, dict) or "id" not in chat:
        return Update(update_id=int(raw["update_id"]), chat_id=0, chat_type="", text=None)
    text = message.get("text")
    return Update(
        update_id=int(raw["update_id"]),
        chat_id=int(chat["id"]),
        chat_type=str(chat.get("type", "")),
        text=text if isinstance(text, str) else None,
    )


class TelegramBotApi:
    def __init__(self, token: str, client: httpx.Client) -> None:
        self._base = f"{_API}/bot{token}"
        self._client = client

    def _call(self, method: str, **payload: Any) -> dict[str, Any]:
        try:
            response = self._client.post(f"{self._base}/{method}", json=payload)
            response.raise_for_status()
            body: dict[str, Any] = response.json()
        except (httpx.HTTPError, ValueError):
            raise TelegramError(f"telegram {method} failed") from None
        return body

    def get_updates(self, offset: int, timeout: int) -> list[Update]:
        body = self._call("getUpdates", offset=offset, timeout=timeout)
        return [parse_update(raw) for raw in body.get("result", [])]

    def send_text(self, chat_id: int, text: str) -> None:
        # No parse_mode: model and document text is shown literally, never as markup.
        for part in split_message(text) if text else []:
            self._call("sendMessage", chat_id=chat_id, text=part)
