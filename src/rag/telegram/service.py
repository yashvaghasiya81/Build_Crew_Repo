"""The bot's one entry point: `handle_update` (spec 006).

Order for every update: ignore anything that is not a private chat (FR-012); reply to a
non-text message (TEXT_ONLY); then the command or question. A question is sent to `/chat` only
when the chat is linked (FR-001). The bot shows the answer text it gets back unchanged (FR-015).

A link lasts 24 hours from the redeem (FR-019). Its access token lasts 15 minutes; the bot renews
it with the link token just before it ends, and once more if `/chat` still answers 401. When
renewal is refused, the link has ended: the bot forgets it and asks the user to link again.

Logs carry a hash of the chat id and an outcome code, never the question, the answer, a citation
excerpt or the link code (FR-014).
"""

import hashlib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from structlog.typing import FilteringBoundLogger

from rag.telegram import messages
from rag.telegram.base import ApiClient, Link, LinkStore, TelegramApi, Update

_NON_PRIVATE_IGNORED = "ignored_non_private"
# Renew a token this many seconds before it ends, so it does not expire on the way to /chat.
_RENEW_MARGIN_SECONDS = 30


@dataclass
class BotDeps:
    api: ApiClient
    links: LinkStore
    telegram: TelegramApi
    logger: FilteringBoundLogger
    # Wall-clock seconds: token expiry is stored in Redis and must survive a bot restart.
    clock: Callable[[], float] = field(default=time.time)


def chat_hash(chat_id: int) -> str:
    return hashlib.sha256(str(chat_id).encode("ascii")).hexdigest()[:16]


def _reply(deps: BotDeps, chat_id: int, text: str, outcome: str) -> None:
    deps.telegram.send_text(chat_id, text)
    deps.logger.info("telegram_message", chat_hash=chat_hash(chat_id), outcome=outcome)


def handle_update(update: Update, deps: BotDeps) -> None:
    if update.chat_type != "private":
        # Groups, supergroups, channels and updates with no chat: no reply, no state (FR-012).
        deps.logger.info(
            "telegram_message", chat_hash=chat_hash(update.chat_id), outcome=_NON_PRIVATE_IGNORED
        )
        return
    text = (update.text or "").strip()
    if not text:
        _reply(deps, update.chat_id, messages.TEXT_ONLY, "text_only")
        return
    command, _, argument = text.partition(" ")
    command = command.lower()
    if command == "/start":
        # The web app's "Connect Telegram" link opens the bot with the code as /start <code>.
        if argument.strip():
            _link(deps, update.chat_id, argument)
        else:
            _reply(deps, update.chat_id, messages.LINK_FIRST, "start")
    elif command == "/link":
        _link(deps, update.chat_id, argument)
    elif command == "/logout":
        link = deps.links.get(update.chat_id)
        if link is not None:
            deps.api.unlink(link.link_token)  # revoke at the API too (FR-010)
        deps.links.delete(update.chat_id)
        _reply(deps, update.chat_id, messages.LINK_FIRST, "logout")  # FR-010: the link-first text
    elif command == "/new":
        _new_session(deps, update.chat_id)
    else:
        _question(deps, update.chat_id, text)


def _link(deps: BotDeps, chat_id: int, argument: str) -> None:
    code = argument.strip()
    issued = deps.api.redeem(code) if code else None
    if issued is None:
        # The code is never logged: only the outcome is.
        _reply(deps, chat_id, messages.COULD_NOT_LINK, "link_failed")
        return
    link = Link(
        token=issued.access_token,
        session_id=uuid.uuid4(),
        link_token=issued.link_token,
        token_expires_at=deps.clock() + issued.expires_in,
    )
    deps.links.save(chat_id, link, issued.link_expires_in)
    hours = max(1, round(issued.link_expires_in / 3600))
    _reply(deps, chat_id, messages.linked(hours), "linked")


def _renew(deps: BotDeps, chat_id: int, link: Link) -> str | None:
    """A new access token from the link token, stored for the chat; None if the link has ended."""
    renewed = deps.api.refresh(link.link_token)
    if renewed is None:
        return None
    token, expires_in = renewed
    deps.links.set_token(chat_id, token, deps.clock() + expires_in)
    deps.logger.info("telegram_token_renewed", chat_hash=chat_hash(chat_id))
    return token


def _new_session(deps: BotDeps, chat_id: int) -> None:
    link = deps.links.get(chat_id)
    if link is None:
        _reply(deps, chat_id, messages.LINK_FIRST, "unlinked")
        return
    deps.links.set_session(chat_id, uuid.uuid4())
    _reply(deps, chat_id, messages.NEW_SESSION, "new_session")


def _question(deps: BotDeps, chat_id: int, question: str) -> None:
    link = deps.links.get(chat_id)
    if link is None:
        # No link, no call to /chat, and the same text whatever the question (FR-001).
        _reply(deps, chat_id, messages.LINK_FIRST, "unlinked")
        return
    token: str | None = link.token
    if deps.clock() >= link.token_expires_at - _RENEW_MARGIN_SECONDS:
        token = _renew(deps, chat_id, link)
    result = deps.api.ask(token, question, link.session_id) if token else None
    if result is not None and result.status == "unauthorized":
        # The API refused the token before any model call, so one renewal and retry is free.
        token = _renew(deps, chat_id, link)
        result = deps.api.ask(token, question, link.session_id) if token else None
    if result is None or result.status == "unauthorized":
        # The 24-hour link ended, was revoked, or its user is gone: link again (FR-011, FR-019).
        deps.links.delete(chat_id)
        _reply(deps, chat_id, messages.LINK_FIRST, "link_ended")
    elif result.status == "invalid":
        _reply(deps, chat_id, messages.INVALID_QUESTION, "invalid")
    elif result.status == "unavailable" or not result.answer:
        _reply(deps, chat_id, messages.UNAVAILABLE, "unavailable")
    else:
        _reply(deps, chat_id, result.answer, "answered")
