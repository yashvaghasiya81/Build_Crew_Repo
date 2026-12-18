"""Hybrid retrieval on Postgres (spec 003): exact terms are found by keyword search."""

import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from rag.retrieval import PgChunkSearch, RetrievalConfig, Retriever
from tests.chat_fakes import make_user
from tests.conftest import ChatCorpus, insert_document
from tests.ingestion_fakes import FakeEmbedder

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]


@pytest.mark.spec("003", "FR-018")
def test_exact_term_is_found_by_keyword_search(
    owner_engine: Engine, as_role: AsRole, chat_corpus: ChatCorpus
) -> None:
    u = chat_corpus.users
    # A hash embedder gives meaningless vectors, so only keyword search can find the term.
    embedder = FakeEmbedder()
    with owner_engine.begin() as conn:
        insert_document(
            conn,
            "Filler",
            [f"general office information page {i}" for i in range(40)],
            [],
            [u.hr],
            embedder,
        )
        target, _ = insert_document(
            conn,
            "Travel codes",
            ["Approved travel budget code TRV-88213 applies to all client visits."],
            [],
            [u.hr],
            embedder,
        )

    @contextmanager
    def sessions(user_id: uuid.UUID) -> Iterator[Session]:
        with as_role("rag_app", user_id) as s:
            yield s

    config = RetrievalConfig(top_k=8)
    retriever = Retriever(sessions, PgChunkSearch(config), embedder, config)
    rows = retriever.retrieve("Which budget code is TRV-88213?", make_user(u.alice, [u.hr]))

    assert len(rows) == config.top_k
    assert target in {r.document_id for r in rows}
