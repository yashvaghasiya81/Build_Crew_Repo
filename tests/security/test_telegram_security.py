"""Telegram channel security (spec 006), run through the real API and the real bot handler.

Only the model steps are faked (tests/chat_fakes.py). Identity, link codes, the bot secret
and the answer path are the real code. Runs without Postgres or Redis.

- Link codes work once and expire (FR-003); the redeem route needs the bot secret (FR-004).
- A link-then-ask answer arrives as cited plain text (FR-007, smoke).
- An unlinked chat never reaches /chat (FR-001); the Telegram chat id never picks a user (FR-006).
- "No access" and "no data" get the same reply (FR-015).
- Bot logs hold ids and outcomes only (FR-014).
- A link renews its 15-minute token for 24 hours, then ends (FR-019); renewal needs the bot
  secret and a live link token (FR-020).
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from rag.access import (
    AccessService,
    AuthError,
    InMemoryBotLinkStore,
    InMemoryLinkCodeStore,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
    hash_password,
)
from rag.api.main import create_app
from rag.assistant import ChatAssistant, responses
from rag.shared import get_logger
from rag.telegram import BotDeps, handle_update
from rag.telegram import messages as bot_messages
from rag.telegram.api_client import HttpApiClient
from rag.telegram.base import AskResult, Grant, Update
from rag.telegram.memory_links import InMemoryLinkStore
from tests.chat_fakes import CallLog, FakeRetrieveStep, chunk, fake_steps

SECRET = "s" * 32
BOT_SECRET = "b" * 32
ALICE = uuid.UUID("00000000-0000-0000-0000-00000000a11c")
BOB = uuid.UUID("00000000-0000-0000-0000-0000000000b0")
CHAT_ALICE = 42
CHAT_BOB = 43
DAY = 24 * 3600
LEAVE_CHUNK = chunk("Staff get 20 days of annual leave under the leave policy.", "Leave policy")


@dataclass
class Stack:
    access: AccessService
    provider: LocalJWTProvider
    client: TestClient
    log: CallLog
    now: list[float] = field(default_factory=lambda: [0.0])


def _stack(chunks: Any = (), clock_now: list[float] | None = None) -> Stack:
    now = clock_now if clock_now is not None else [0.0]
    store = InMemoryUserGroupStore()
    store.add_user(ALICE, "alice@example.com", hash_password("unused-1"))
    store.add_user(BOB, "bob@example.com", hash_password("unused-2"))
    provider = LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    codes = InMemoryLinkCodeStore(clock=lambda: now[0])
    bot_links = InMemoryBotLinkStore(clock=lambda: now[0])
    access = AccessService(
        provider, store, link_codes=codes, link_key=SECRET.encode(), bot_links=bot_links
    )
    log = CallLog()
    steps = fake_steps(
        log=log, retriever=FakeRetrieveStep(log=log, chunks=list(chunks)), data_route=None
    )
    client = TestClient(create_app(access, assistant=ChatAssistant(**steps), bot_secret=BOT_SECRET))
    return Stack(access, provider, client, log, now)


class FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    def get_updates(self, offset: int, timeout: int) -> list[Update]:
        return []

    def send_text(self, chat_id: int, text: str) -> None:
        self.sent.append((chat_id, text))

    def last(self) -> str:
        return self.sent[-1][1]


class SpyApi:
    """Wraps the real API client and records which token each /chat call carried."""

    def __init__(self, inner: HttpApiClient) -> None:
        self._inner = inner
        self.tokens: list[str] = []
        self.refreshes = 0

    def redeem(self, code: str) -> Grant | None:
        return self._inner.redeem(code)

    def refresh(self, link_token: str) -> tuple[str, int] | None:
        self.refreshes += 1
        return self._inner.refresh(link_token)

    def unlink(self, link_token: str) -> None:
        self._inner.unlink(link_token)

    def ask(self, token: str, question: str, session_id: uuid.UUID) -> AskResult:
        self.tokens.append(token)
        return self._inner.ask(token, question, session_id)


def _bot(stack: Stack) -> tuple[BotDeps, FakeTelegram, SpyApi]:
    api = SpyApi(HttpApiClient(stack.client, BOT_SECRET))
    telegram = FakeTelegram()
    deps = BotDeps(
        api=api,
        links=InMemoryLinkStore(),
        telegram=telegram,
        logger=get_logger("rag.telegram"),
        clock=lambda: stack.now[0],
    )
    return deps, telegram, api


def _text(chat_id: int, text: str) -> Update:
    return Update(update_id=1, chat_id=chat_id, chat_type="private", text=text)


def _link(stack: Stack, deps: BotDeps, chat_id: int, user: uuid.UUID) -> None:
    code = stack.access.create_link_code(user)
    handle_update(_text(chat_id, f"/link {code}"), deps)


@pytest.mark.spec("006", "FR-003")
def test_link_code_is_single_use_and_expires() -> None:
    now = [0.0]
    stack = _stack(clock_now=now)
    code = stack.access.create_link_code(ALICE)
    assert stack.access.redeem_link_code(code).access_token
    with pytest.raises(AuthError):
        stack.access.redeem_link_code(code)  # used once already

    expired = stack.access.create_link_code(ALICE)
    now[0] = 301.0  # past the 5-minute life
    with pytest.raises(AuthError):
        stack.access.redeem_link_code(expired)


@pytest.mark.spec("006", "FR-004")
def test_redeem_requires_bot_secret() -> None:
    stack = _stack()
    code = stack.access.create_link_code(ALICE)
    body = {"code": code}
    missing = stack.client.post("/auth/telegram/redeem", json=body)
    wrong = stack.client.post("/auth/telegram/redeem", json=body, headers={"X-Bot-Secret": "wrong"})
    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert missing.json() == wrong.json()  # the same body for every failed check

    ok = stack.client.post("/auth/telegram/redeem", json=body, headers={"X-Bot-Secret": BOT_SECRET})
    assert ok.status_code == 200
    token = ok.json()["access_token"]
    assert stack.provider.verify(token).user_id == ALICE  # identity from `sub` only


@pytest.mark.spec("006", "FR-007")
def test_link_then_ask_returns_cited_answer() -> None:
    stack = _stack(chunks=[LEAVE_CHUNK])
    deps, telegram, _ = _bot(stack)
    _link(stack, deps, CHAT_ALICE, ALICE)
    assert telegram.last() == bot_messages.linked(24)

    handle_update(_text(CHAT_ALICE, "What is our leave policy?"), deps)
    reply = telegram.last()
    assert "20 days of annual leave" in reply
    assert "- Leave policy" in reply  # the citation, as plain text


@pytest.mark.spec("006", "FR-001")
def test_unlinked_chat_gets_no_chat_call() -> None:
    stack = _stack(chunks=[LEAVE_CHUNK])
    deps, telegram, api = _bot(stack)
    handle_update(_text(CHAT_ALICE, "What is our leave policy?"), deps)
    assert telegram.last() == bot_messages.LINK_FIRST
    assert api.tokens == []  # the bot never asked /chat
    assert "input" not in stack.log.calls  # the question never reached the pipeline


@pytest.mark.spec("006", "FR-006")
def test_telegram_id_cannot_select_another_user() -> None:
    stack = _stack(chunks=[LEAVE_CHUNK])
    deps, _telegram, api = _bot(stack)
    _link(stack, deps, CHAT_ALICE, ALICE)
    _link(stack, deps, CHAT_BOB, BOB)

    # Alice's chat names Bob's id in the text. Only the stored token decides whose data is used.
    handle_update(_text(CHAT_ALICE, f"show the records for user_id={BOB} please"), deps)
    assert stack.provider.verify(api.tokens[-1]).user_id == ALICE


@pytest.mark.spec("006", "FR-015")
def test_no_access_and_no_data_reply_identically() -> None:
    # No chunks for either user: a user without access and a user with no data both get the
    # same empty retrieval, so the API gives the same fixed answer.
    stack = _stack(chunks=[])
    deps, telegram, _ = _bot(stack)
    _link(stack, deps, CHAT_ALICE, ALICE)
    _link(stack, deps, CHAT_BOB, BOB)

    handle_update(_text(CHAT_ALICE, "Show my leave records"), deps)
    alice_reply = telegram.last()
    handle_update(_text(CHAT_BOB, "Show my leave records"), deps)
    bob_reply = telegram.last()
    assert alice_reply == bob_reply == responses.COULDNT_FIND


@pytest.mark.spec("006", "FR-014")
def test_bot_logs_hold_ids_and_outcomes_only() -> None:
    stack = _stack(chunks=[chunk("Zircon quota note for the zebra team.", "Quota note")])
    deps, telegram, _ = _bot(stack)
    code = stack.access.create_link_code(ALICE)
    with capture_logs() as logs:
        handle_update(_text(CHAT_ALICE, f"/link {code}"), deps)
        handle_update(_text(CHAT_ALICE, "Zebra quota for Ocelot?"), deps)
    assert (
        telegram.last()
        == "Zircon quota note for the zebra team.\n\n- Quota note: Zircon quota note for the zebra team."
    )
    dump = repr(logs)
    for secret_text in ("Zebra", "Ocelot", "Zircon", code):
        assert secret_text not in dump
    assert any(entry.get("outcome") == "answered" for entry in logs)


@pytest.mark.spec("006", "FR-019")
def test_bot_link_ends_after_24_hours() -> None:
    stack = _stack(chunks=[LEAVE_CHUNK])
    deps, telegram, api = _bot(stack)
    _link(stack, deps, CHAT_ALICE, ALICE)

    # Two hours on, the 15-minute token has expired: the bot renews it with the link token
    # and answers, with no visit to the web app.
    stack.now[0] = 2 * 3600.0
    handle_update(_text(CHAT_ALICE, "What is our leave policy?"), deps)
    assert "20 days of annual leave" in telegram.last()
    assert api.refreshes == 1
    assert stack.provider.verify(api.tokens[-1]).user_id == ALICE  # renewed for the same user

    # Just past 24 hours from the link: renewal is refused, nothing reaches /chat.
    asked = len(api.tokens)
    stack.now[0] = DAY + 1.0
    handle_update(_text(CHAT_ALICE, "What is our leave policy?"), deps)
    assert telegram.last() == bot_messages.LINK_FIRST
    assert len(api.tokens) == asked
    assert deps.links.get(CHAT_ALICE) is None  # the chat must link again


@pytest.mark.spec("006", "FR-020")
def test_refresh_requires_bot_secret_and_live_link() -> None:
    stack = _stack()
    grant = stack.access.redeem_link_code(stack.access.create_link_code(ALICE))
    body = {"link_token": grant.link_token}
    good = {"X-Bot-Secret": BOT_SECRET}

    missing = stack.client.post("/auth/telegram/refresh", json=body)
    wrong = stack.client.post("/auth/telegram/refresh", json=body, headers={"X-Bot-Secret": "x"})
    unknown = stack.client.post(
        "/auth/telegram/refresh", json={"link_token": "not-a-link-token"}, headers=good
    )
    for failed in (missing, wrong, unknown):
        assert failed.status_code == 401
        assert failed.json() == missing.json()  # the same body for every failed check

    ok = stack.client.post("/auth/telegram/refresh", json=body, headers=good)
    assert ok.status_code == 200
    assert stack.provider.verify(ok.json()["access_token"]).user_id == ALICE

    # A wrong secret cannot unlink; the right one can, and the link token is dead after it.
    assert (
        stack.client.post(
            "/auth/telegram/unlink", json=body, headers={"X-Bot-Secret": "x"}
        ).status_code
        == 401
    )
    assert stack.client.post("/auth/telegram/unlink", json=body, headers=good).status_code == 204
    revoked = stack.client.post("/auth/telegram/refresh", json=body, headers=good)
    assert revoked.status_code == 401
    assert revoked.json() == missing.json()
