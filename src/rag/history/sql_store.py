"""Chat history in Postgres (spec 014): `chat_conversations` and `chat_messages`.

Every statement runs inside `sessions(user_id)` (a `user_session` as `rag_app`, so the RLS
policy `user_id = app_current_user()` applies) AND carries `user_id = :uid` itself: either
layer alone keeps one user's history away from another (FR-005, FR-006).
"""

import json
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from rag.history.base import ConversationDetail, ConversationSummary, SavedTurn
from rag.shared import Citation

Sessions = Callable[[uuid.UUID], AbstractContextManager[Session]]

_SUMMARY_COLUMNS = "id, title, pinned, created_at, updated_at"


def _summary(row: Any) -> ConversationSummary:
    return ConversationSummary(
        id=row.id,
        title=row.title,
        pinned=row.pinned,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _citations_json(citations: Sequence[Citation]) -> str:
    # Only what the user was shown: title, excerpt, kind. No chunk or document ids.
    return json.dumps(
        [
            {"document_title": c.document_title, "excerpt": c.excerpt, "kind": c.kind}
            for c in citations
        ]
    )


def _citations(raw: Any) -> tuple[Citation, ...]:
    items = raw if isinstance(raw, list) else json.loads(raw or "[]")
    return tuple(
        Citation(
            document_title=str(c.get("document_title", "")),
            excerpt=str(c.get("excerpt", "")),
            kind="table" if c.get("kind") == "table" else "document",
        )
        for c in items
        if isinstance(c, dict)
    )


def _turn(row: Any) -> SavedTurn:
    return SavedTurn(
        question=row.question,
        answer=row.answer,
        kind=row.kind,
        note=row.note,
        citations=_citations(row.citations),
        created_at=row.created_at,
    )


def _like(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class SqlHistoryStore:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    def save_turn(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, title: str, turn: SavedTurn
    ) -> None:
        with self._sessions(user_id) as s:
            s.execute(
                text(
                    "INSERT INTO chat_conversations (user_id, id, title) VALUES (:uid, :cid, :title) "
                    "ON CONFLICT (user_id, id) DO UPDATE SET updated_at = now()"
                ),
                {"uid": user_id, "cid": conversation_id, "title": title},
            )
            s.execute(
                text(
                    "INSERT INTO chat_messages "
                    "(user_id, conversation_id, question, answer, kind, note, citations) "
                    "VALUES (:uid, :cid, :q, :a, :kind, :note, CAST(:cit AS jsonb))"
                ),
                {
                    "uid": user_id,
                    "cid": conversation_id,
                    "q": turn.question,
                    "a": turn.answer,
                    "kind": turn.kind,
                    "note": turn.note,
                    "cit": _citations_json(turn.citations),
                },
            )

    def search(
        self, user_id: uuid.UUID, query: str | None, limit: int
    ) -> list[ConversationSummary]:
        sql = f"SELECT {_SUMMARY_COLUMNS} FROM chat_conversations c WHERE c.user_id = :uid"
        params: dict[str, Any] = {"uid": user_id, "limit": limit}
        if query:
            sql += (
                " AND (c.title ILIKE :q OR EXISTS (SELECT 1 FROM chat_messages m"
                " WHERE m.user_id = c.user_id AND m.conversation_id = c.id"
                " AND (m.question ILIKE :q OR m.answer ILIKE :q)))"
            )
            params["q"] = _like(query)
        sql += " ORDER BY c.pinned DESC, c.updated_at DESC LIMIT :limit"
        with self._sessions(user_id) as s:
            return [_summary(r) for r in s.execute(text(sql), params)]

    def get(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> ConversationDetail | None:
        params = {"uid": user_id, "cid": conversation_id}
        with self._sessions(user_id) as s:
            row = s.execute(
                text(
                    f"SELECT {_SUMMARY_COLUMNS} FROM chat_conversations "
                    "WHERE user_id = :uid AND id = :cid"
                ),
                params,
            ).first()
            if row is None:
                return None
            turns = s.execute(
                text(
                    "SELECT question, answer, kind, note, citations, created_at FROM chat_messages "
                    "WHERE user_id = :uid AND conversation_id = :cid ORDER BY id"
                ),
                params,
            )
            return ConversationDetail(_summary(row), tuple(_turn(t) for t in turns))

    def recent_turns(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, limit: int
    ) -> list[SavedTurn]:
        with self._sessions(user_id) as s:
            rows = s.execute(
                text(
                    "SELECT question, answer, kind, note, citations, created_at FROM chat_messages "
                    "WHERE user_id = :uid AND conversation_id = :cid ORDER BY id DESC LIMIT :limit"
                ),
                {"uid": user_id, "cid": conversation_id, "limit": limit},
            ).all()
        return [_turn(r) for r in reversed(rows)]

    def update(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        title: str | None,
        pinned: bool | None,
    ) -> ConversationSummary | None:
        with self._sessions(user_id) as s:
            row = s.execute(
                text(
                    "UPDATE chat_conversations SET "
                    "title = COALESCE(:title, title), pinned = COALESCE(:pinned, pinned) "
                    f"WHERE user_id = :uid AND id = :cid RETURNING {_SUMMARY_COLUMNS}"
                ),
                {"uid": user_id, "cid": conversation_id, "title": title, "pinned": pinned},
            ).first()
            return _summary(row) if row is not None else None

    def delete(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> bool:
        with self._sessions(user_id) as s:
            result = s.execute(
                text("DELETE FROM chat_conversations WHERE user_id = :uid AND id = :cid"),
                {"uid": user_id, "cid": conversation_id},
            )
            return bool(getattr(result, "rowcount", 0))
