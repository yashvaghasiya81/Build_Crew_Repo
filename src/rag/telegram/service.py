"""The bot's one entry point: `handle_update` (spec 006).

Order for every update: ignore anything that is not a private chat (FR-012); reply to a
non-text message (TEXT_ONLY); then the command or question. A question is sent to `/chat` only
when the chat is linked (FR-001). The bot shows the answer text it gets back unchanged (FR-015).

Logs carry a hash of the chat id and an outcome code, never the question, the answer, a citation
excerpt or the link code (FR-014).
"""

import hashlib
import uuid
from dataclasses import dataclass

from structlog.typing import FilteringBoundLogger

from rag.telegram import messages
from rag.telegram.base import ApiClient, Link, LinkStore, TelegramApi, Update

_NON_PRIVATE_IGNORED = "ignored_non_private"


@dataclass
class BotDeps:
    api: ApiClient
    links: LinkStore
    telegram: TelegramApi
    logger: FilteringBoundLogger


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
    token, expires_in = issued
    deps.links.save(chat_id, Link(token=token, session_id=uuid.uuid4()), expires_in)
    _reply(deps, chat_id, messages.LINKED, "linked")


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
    result = deps.api.ask(link.token, question, link.session_id)
    if result.status == "unauthorized":
        # The token expired or was revoked: forget it and ask for a new link (FR-011).
        deps.links.delete(chat_id)
        _reply(deps, chat_id, messages.LINK_FIRST, "token_rejected")
    elif result.status == "invalid":
        _reply(deps, chat_id, messages.INVALID_QUESTION, "invalid")
    elif result.status == "unavailable" or not result.answer:
        _reply(deps, chat_id, messages.UNAVAILABLE, "unavailable")
    else:
        _reply(deps, chat_id, result.answer, "answered")
