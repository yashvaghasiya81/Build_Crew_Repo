"""Reciprocal rank fusion of the semantic and keyword result lists (spec 003 FR-017)."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from rag.retrieval import RetrievalConfig, Retriever, reciprocal_rank_fusion
from tests.chat_fakes import BagOfWordsEmbedder, chunk, make_user


def test_rrf_sums_reciprocal_ranks_and_keeps_k() -> None:
    a, b, c, d = (chunk(t) for t in "abcd")
    fused = reciprocal_rank_fusion([[a, b, c], [c, d]], k=3, rrf_k=60)
    # c = 1/63 + 1/61 > a = 1/61 > b = d = 1/62; the b/d tie keeps first-seen order (b).
    assert [x.chunk_id for x in fused] == [c.chunk_id, a.chunk_id, b.chunk_id]
    assert [x.rank for x in fused] == [1, 2, 3]


def test_rrf_never_adds_a_chunk_and_handles_empty_lists() -> None:
    a = chunk("a")
    assert reciprocal_rank_fusion([[], []], k=5) == []
    assert [x.chunk_id for x in reciprocal_rank_fusion([[a], []], k=5)] == [a.chunk_id]


class _ScriptedSearch:
    """Returns fixed semantic and keyword lists and records the `n` each was asked for."""

    def __init__(self, semantic: list, keyword: list) -> None:  # type: ignore[type-arg]
        self._semantic, self._keyword = semantic, keyword
        self.asked: list[tuple[str, int]] = []

    def semantic(self, session, user, query_vector, n):  # type: ignore[no-untyped-def]
        self.asked.append(("semantic", n))
        return self._semantic[:n]

    def keyword(self, session, user, question, n):  # type: ignore[no-untyped-def]
        self.asked.append(("keyword", n))
        return self._keyword[:n]


@contextmanager
def _no_session(user_id: uuid.UUID) -> Iterator[None]:
    yield None


@pytest.mark.spec("003", "FR-017")
def test_semantic_and_keyword_results_are_fused_to_k() -> None:
    config = RetrievalConfig(top_k=3, candidates_multiplier=2, rrf_k=60)
    semantic = [chunk(f"s{i}") for i in range(6)]
    shared = semantic[4]
    keyword = [shared, chunk("k1")]
    search = _ScriptedSearch(semantic, keyword)
    retriever = Retriever(_no_session, search, BagOfWordsEmbedder(), config)  # type: ignore[arg-type]

    rows = retriever.retrieve("question", make_user(uuid.uuid4()))

    assert search.asked == [("semantic", 6), ("keyword", 6)]  # top_k * multiplier each
    assert len(rows) == 3
    # The chunk found by both searches outranks every chunk found by only one.
    assert rows[0].chunk_id == shared.chunk_id
    assert {r.chunk_id for r in rows} <= {c.chunk_id for c in semantic + keyword}
