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
    """A linked chat: the user's current access token and when it ends (unix seconds), the link
    token that renews it for the link's life (FR-019), and the current session id."""

    token: str
    session_id: uuid.UUID
    link_token: str
    token_expires_at: float


@dataclass(frozen=True)
class Grant:
    """What redeeming a link code returns."""

    access_token: str
    expires_in: int
    link_token: str
    link_expires_in: int


@dataclass(frozen=True)
class AskResult:
    """What `/chat` gave back, already as plain text. `answer` is shown exactly as returned."""

    status: Literal["ok", "unauthorized", "invalid", "unavailable"]
    answer: str = ""


class TelegramApi(Protocol):
    def get_updates(self, offset: int, timeout: int) -> list[Update]: ...

    def send_text(self, chat_id: int, text: str) -> None: ...


class ApiClient(Protocol):
    def redeem(self, code: str) -> Grant | None:
        """Trade a link code for a token and a link token; None if the code is not accepted."""
        ...

    def refresh(self, link_token: str) -> tuple[str, int] | None:
        """A new (access_token, expires_in) for a live link; None if the link has ended."""
        ...

    def unlink(self, link_token: str) -> None:
        """Revoke the link token at the API. Best effort: never raises."""
        ...

    def ask(self, token: str, question: str, session_id: uuid.UUID) -> AskResult: ...


class LinkStore(Protocol):
    def get(self, chat_id: int) -> Link | None: ...

    def save(self, chat_id: int, link: Link, ttl_seconds: int) -> None: ...

    def set_session(self, chat_id: int, session_id: uuid.UUID) -> None:
        """Change the session id and keep the link's time-to-live."""
        ...

    def set_token(self, chat_id: int, token: str, expires_at: float) -> None:
        """Store a renewed access token and keep the link's time-to-live."""
        ...

    def delete(self, chat_id: int) -> None: ...
