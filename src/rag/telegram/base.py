"""Protocols and value types of the Telegram channel (spec 006).

The channel talks to the API over HTTP (`ApiClient`) and to Telegram over its Bot API
(`TelegramApi`). It keeps one record per linked chat (`LinkStore`). It never imports the
assistant or the access layer; identity is the token it holds, and only the API reads it.
"""

import uuid
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Update:
    """The part of a Telegram update the bot uses. The chat id is a lookup key, never identity."""

    update_id: int
    chat_id: int
    chat_type: str  # "private", "group", "supergroup" or "channel"
    text: str | None


@dataclass(frozen=True)
class Link:
    """A linked chat: the user's token (from the link code) and the current session id."""

    token: str
    session_id: uuid.UUID


@dataclass(frozen=True)
class AskResult:
    """What `/chat` gave back, already as plain text. `answer` is shown exactly as returned."""

    status: Literal["ok", "unauthorized", "invalid", "unavailable"]
    answer: str = ""


class TelegramApi(Protocol):
    def get_updates(self, offset: int, timeout: int) -> list[Update]: ...

    def send_text(self, chat_id: int, text: str) -> None: ...


class ApiClient(Protocol):
    def redeem(self, code: str) -> tuple[str, int] | None:
        """Trade a link code for (access_token, expires_in); None if the code is not accepted."""
        ...

    def ask(self, token: str, question: str, session_id: uuid.UUID) -> AskResult: ...


class LinkStore(Protocol):
    def get(self, chat_id: int) -> Link | None: ...

    def save(self, chat_id: int, link: Link, ttl_seconds: int) -> None: ...

    def set_session(self, chat_id: int, session_id: uuid.UUID) -> None:
        """Change the session id and keep the link's time-to-live."""
        ...

    def delete(self, chat_id: int) -> None: ...
