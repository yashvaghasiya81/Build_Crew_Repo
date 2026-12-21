"""The bot's HTTP client for the API (spec 006): `POST /auth/telegram/redeem` and `POST /chat`.

It only sends a token, a question and a session id, and it reads the reply as plain text. It
never retries `/chat` (that would repeat model cost) and never reports which check failed.
"""

import uuid
from typing import Any

import httpx

from rag.shared import readable_title
from rag.telegram.base import AskResult

_TIMEOUT_SECONDS = 120.0  # covers intent (20 s) + fallback + answer (40 s) in the API config


def format_answer(body: dict[str, Any]) -> str:
    """The answer, then one plain "Sources:" line with each cited document's readable name
    (spec 013 FR-009). The answer already carries the content, so excerpts are not repeated;
    file names (which Telegram turns into links) are never shown."""
    answer = str(body.get("answer", ""))
    names: list[str] = []
    for c in body.get("citations") or []:
        title = str(c.get("document_title", ""))
        # A table citation is already a description, not a file name.
        name = title if c.get("kind") == "table" else readable_title(title)
        if name and name not in names:
            names.append(name)
    if not names:
        return answer
    return f"{answer}\n\nSources: {', '.join(names)}"


class HttpApiClient:
    def __init__(self, client: httpx.Client, bot_secret: str) -> None:
        # `client` carries the base URL (the API, or the test client in tests).
        self._client = client
        self._bot_secret = bot_secret

    def redeem(self, code: str) -> tuple[str, int] | None:
        try:
            response = self._client.post(
                "/auth/telegram/redeem",
                json={"code": code},
                headers={"X-Bot-Secret": self._bot_secret},
                timeout=_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        body = response.json()
        return str(body["access_token"]), int(body["expires_in"])

    def ask(self, token: str, question: str, session_id: uuid.UUID) -> AskResult:
        try:
            response = self._client.post(
                "/chat",
                json={"question": question, "session_id": str(session_id)},
                headers={"Authorization": f"Bearer {token}"},
                timeout=_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError:
            return AskResult("unavailable")
        if response.status_code == 200:
            return AskResult("ok", format_answer(response.json()))
        if response.status_code == 401:
            return AskResult("unauthorized")
        if response.status_code == 422:
            return AskResult("invalid")
        return AskResult("unavailable")
