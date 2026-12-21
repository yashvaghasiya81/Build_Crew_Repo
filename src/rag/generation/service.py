"""Entry point of generation/: `AnswerWriter.answer(question, chunks, history, data)`.

Calls the `answer` task through the model router, then keeps only citations whose label
was given to the model for this request (spec 003 FR-027). Labels `S<n>` map to the
retrieved chunks; `T1` maps to a table citation when rows were given (spec 004). With no
valid citation left the result is None, which the assistant turns into the one
"couldn't find" response (FR-028). Excerpts are cut from the stored chunk text by the
server, never written by the model (FR-026).
"""

from collections.abc import Sequence

from pydantic import ValidationError

from rag.generation.prompt import (
    ANSWER_INSTRUCTION,
    OVERVIEW_INSTRUCTION,
    TABLE_LABEL,
    AnswerSchema,
    build_answer_user_content,
    source_label,
)
from rag.shared import AnswerDraft, Citation, ModelClient, QueryResult, RetrievedChunk, Turn

ANSWER_TASK = "answer"


class AnswerWriter:
    def __init__(self, client: ModelClient, excerpt_chars: int = 240) -> None:
        self._client = client
        self._excerpt_chars = excerpt_chars

    def answer(
        self,
        question: str,
        chunks: Sequence[RetrievedChunk],
        history: Sequence[Turn],
        data: QueryResult | None = None,
        cover_all: bool = False,
    ) -> AnswerDraft | None:
        """`cover_all` (spec 013 overview): every chunk is a document the user asked about."""
        if not chunks and data is None:
            return None
        content = build_answer_user_content(question, chunks, history, data)
        instruction = OVERVIEW_INSTRUCTION if cover_all else ANSWER_INSTRUCTION
        reply = self._client.complete(ANSWER_TASK, instruction, content, AnswerSchema)
        try:
            parsed = AnswerSchema.model_validate_json(reply.text)
        except ValidationError:
            return None  # unreadable output has no valid citation
        citations = self._citations(parsed.citations, chunks, data)
        text = parsed.answer.strip()
        if not text or not citations:
            return None
        return AnswerDraft(text=text, citations=citations, models=(reply.model,))

    def _citations(
        self,
        labels: Sequence[str],
        chunks: Sequence[RetrievedChunk],
        data: QueryResult | None,
    ) -> tuple[Citation, ...]:
        by_label = {source_label(i): c for i, c in enumerate(chunks)}
        out: list[Citation] = []
        seen: set[str] = set()
        for raw in labels:
            label = str(raw).strip().upper()
            if label in seen:
                continue
            seen.add(label)
            if label in by_label:
                c = by_label[label]
                out.append(
                    Citation(
                        document_title=c.document_title,
                        excerpt=c.text[: self._excerpt_chars],
                        chunk_id=c.chunk_id,
                        document_id=c.document_id,
                    )
                )
            elif label == TABLE_LABEL and data is not None:
                # A table citation names the table, never a row value (spec 004 FR-004).
                for title in data.sources or data.tables:
                    out.append(Citation(document_title=title, excerpt="", kind="table"))
            # Any other label was never given to the model: dropped (FR-027).
        return tuple(out)
