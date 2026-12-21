"""The bot's HTTP client for the API (spec 006): `POST /auth/telegram/redeem`, `/refresh`,
`/unlink` and `POST /chat`.

It only sends a token, a question and a session id, and it reads the reply as plain text. It
never retries `/chat` (that would repeat model cost) and never reports which check failed.
"""

import uuid
from typing import Any

import httpx

from rag.telegram.base import AskResult, Grant

_TIMEOUT_SECONDS = 120.0  # covers intent (20 s) + fallback + answer (40 s) in the API config


def format_answer(body: dict[str, Any]) -> str:
    """The answer, then one plain line per citation. Table citations carry no excerpt."""
    answer = str(body.get("answer", ""))
    lines = [answer]
    citations = body.get("citations") or []
    if citations:
        lines.append("")
        for c in citations:
            title = str(c.get("document_title", ""))
            excerpt = str(c.get("excerpt", "") or "")
            lines.append(f"- {title}: {excerpt}" if excerpt else f"- {title}")
    return "\n".join(lines)


class HttpApiClient:
    def __init__(self, client: httpx.Client, bot_secret: str) -> None:
        # `client` carries the base URL (the API, or the test client in tests).
        self._client = client
        self._bot_secret = bot_secret

    def _bot_post(self, path: str, body: dict[str, str]) -> httpx.Response | None:
        try:
            return self._client.post(
                path,
                json=body,
                headers={"X-Bot-Secret": self._bot_secret},
                timeout=_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError:
            return None

    def redeem(self, code: str) -> Grant | None:
        response = self._bot_post("/auth/telegram/redeem", {"code": code})
        if response is None or response.status_code != 200:
            return None
        body = response.json()
        return Grant(
            access_token=str(body["access_token"]),
            expires_in=int(body["expires_in"]),
            link_token=str(body["link_token"]),
            link_expires_in=int(body["link_expires_in"]),
        )

    def refresh(self, link_token: str) -> tuple[str, int] | None:
        response = self._bot_post("/auth/telegram/refresh", {"link_token": link_token})
        if response is None or response.status_code != 200:
            return None
        body = response.json()
        return str(body["access_token"]), int(body["expires_in"])

    def unlink(self, link_token: str) -> None:
        # Best effort: the chat forgets the link either way, and the link ends in 24 h at most.
        self._bot_post("/auth/telegram/unlink", {"link_token": link_token})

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
