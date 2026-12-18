"""Invariant 3: chunk queries are filtered in the app query AND by RLS (spec 003).

Each layer is tested alone: the app filter with RLS not in force (as the superuser
owner), and RLS with the app filter removed (as `rag_app`). Either one by itself must
hide every chunk the user may not see, for both the semantic and the keyword search.
"""

import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from rag.retrieval import ChunkSearch, PgChunkSearch, RetrievalConfig, Retriever
from rag.shared import RetrievedChunk, user_session
from tests.chat_fakes import BagOfWordsEmbedder, make_user
from tests.conftest import ChatCorpus, insert_document

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]

CONFIG = RetrievalConfig(top_k=8)
EMBEDDER = BagOfWordsEmbedder()
MODES = ("semantic", "keyword")


class NoAppFilterSearch(PgChunkSearch):
    """The production search with the app-level ACL filter removed, to test RLS alone."""

    acl_filter = "TRUE"


def _search(
    search: ChunkSearch,
    mode: str,
    session: Session,
    user_id: uuid.UUID,
    groups: set[uuid.UUID],
    question: str,
    n: int = 50,
) -> list[RetrievedChunk]:
    user = make_user(user_id, sorted(groups))
    if mode == "semantic":
        return search.semantic(session, user, EMBEDDER.embed([question])[0], n)
    return search.keyword(session, user, question, n)


def _alice_private_question(corpus: ChatCorpus) -> str:
    return f"private notes of alice personal reference code {corpus.canaries[corpus.users.alice]}"


def _assert_no_alice_private(corpus: ChatCorpus, rows: list[RetrievedChunk]) -> None:
    alice = corpus.users.alice
    assert all(r.document_id != corpus.private[alice] for r in rows)
    assert all(corpus.canaries[alice] not in r.text for r in rows)


@pytest.mark.spec("003", "FR-019")
@pytest.mark.parametrize("mode", MODES)
def test_app_filter_alone_hides_forbidden_chunks(
    owner_engine: Engine, chat_corpus: ChatCorpus, mode: str
) -> None:
    corpus, u = chat_corpus, chat_corpus.users
    question = _alice_private_question(corpus)
    # RLS is not in force for the superuser owner: prove the forbidden chunk is reachable.
    with user_session(owner_engine, u.bob) as s:
        unfiltered = _search(NoAppFilterSearch(CONFIG), mode, s, u.bob, {u.sales}, question)
    assert any(r.document_id == corpus.private[u.alice] for r in unfiltered)

    with user_session(owner_engine, u.bob) as s:
        rows = _search(PgChunkSearch(CONFIG), mode, s, u.bob, {u.sales}, question)
    _assert_no_alice_private(corpus, rows)
    # Bob still sees what he may see: the Sales playbook and his own notes.
    with user_session(owner_engine, u.bob) as s:
        own = _search(PgChunkSearch(CONFIG), mode, s, u.bob, {u.sales}, "private notes of bob")
    assert {r.document_id for r in own} >= {corpus.private[u.bob]}


@pytest.mark.spec("003", "FR-020")
@pytest.mark.parametrize("mode", MODES)
def test_rls_alone_hides_forbidden_chunks(
    as_role: AsRole, chat_corpus: ChatCorpus, mode: str
) -> None:
    corpus, u = chat_corpus, chat_corpus.users
    question = _alice_private_question(corpus)
    with as_role("rag_app", u.bob) as s:
        rows = _search(NoAppFilterSearch(CONFIG), mode, s, u.bob, {u.sales}, question)
    _assert_no_alice_private(corpus, rows)
    # Even a forged app filter (Bob claiming the HR group) cannot get past RLS.
    with as_role("rag_app", u.bob) as s:
        forged = _search(PgChunkSearch(CONFIG), mode, s, u.bob, {u.sales, u.hr}, "annual leave")
    assert all(r.document_id != corpus.leave_policy for r in forged)
    # RLS lets Alice (HR) see the HR document through the same role.
    with as_role("rag_app", u.alice) as s:
        hr = _search(NoAppFilterSearch(CONFIG), mode, s, u.alice, {u.hr}, "annual leave policy")
    assert any(r.document_id == corpus.leave_policy for r in hr)


@pytest.fixture
def restrictive_corpus(owner_engine: Engine, chat_corpus: ChatCorpus) -> Iterator[ChatCorpus]:
    """990 chunks no one may see that match the question better than Dave's 10 chunks."""
    u = chat_corpus.users
    with owner_engine.begin() as conn:
        insert_document(
            conn,
            "Hidden",
            [f"expense claim deadline policy item{i}" for i in range(990)],
            [],
            [u.sales],
            EMBEDDER,
        )
        insert_document(
            conn,
            "Dave expenses",
            [f"expense claim deadline policy note {i} for travel receipts" for i in range(10)],
            [u.dave],
            [],
            EMBEDDER,
        )
    yield chat_corpus


@pytest.mark.spec("003", "FR-021")
def test_restrictive_acl_still_returns_k(as_role: AsRole, restrictive_corpus: ChatCorpus) -> None:
    u = restrictive_corpus.users

    @contextmanager
    def sessions(user_id: uuid.UUID) -> Iterator[Session]:
        with as_role("rag_app", user_id) as s:
            yield s

    retriever = Retriever(sessions, PgChunkSearch(CONFIG), EMBEDDER, CONFIG)
    question = "expense claim deadline policy"
    qvec = EMBEDDER.embed([question])[0]
    # Whatever plan the database picks (for so few visible rows it may be an exact scan)...
    with as_role("rag_app", u.dave) as s:
        semantic = PgChunkSearch(CONFIG).semantic(s, make_user(u.dave), qvec, CONFIG.top_k)
    assert len(semantic) == CONFIG.top_k
    assert {r.document_title for r in semantic} == {"Dave expenses"}
    # ...and when the HNSW index is used, where the 990 nearer forbidden chunks would use
    # up a plain index scan. Test-only planner setting; product code never sets it.
    with as_role("rag_app", u.dave) as s:
        s.execute(text("SELECT set_config('enable_seqscan', 'off', true)"))
        via_index = PgChunkSearch(CONFIG).semantic(s, make_user(u.dave), qvec, CONFIG.top_k)
    assert len(via_index) == CONFIG.top_k
    assert {r.document_title for r in via_index} == {"Dave expenses"}

    rows = retriever.retrieve(question, make_user(u.dave))
    assert len(rows) == CONFIG.top_k
    assert {r.document_title for r in rows} == {"Dave expenses"}
