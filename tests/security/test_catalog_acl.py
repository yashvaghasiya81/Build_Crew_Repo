"""Invariant 3 for spec 013: the "which documents can I access?" list is filtered in the app
query AND by RLS on `documents`. Each layer alone must hide every document the user may not see,
and a forbidden title is simply absent (invariant 6)."""

import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from rag.retrieval import PgChunkSearch, RetrievalConfig, Retriever
from rag.shared import user_session
from tests.chat_fakes import BagOfWordsEmbedder, make_user
from tests.conftest import ChatCorpus

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]

CONFIG = RetrievalConfig(top_k=8)


class NoAppFilterSearch(PgChunkSearch):
    """The production search with the app-level ACL filter removed, to test RLS alone."""

    acl_filter = "TRUE"


def _titles(
    search: PgChunkSearch, session: Session, uid: uuid.UUID, groups: set[uuid.UUID]
) -> set[str]:
    return {d.title for d in search.documents(session, make_user(uid, sorted(groups)))}


@pytest.mark.spec("013", "FR-002")
def test_app_filter_alone_hides_forbidden_documents(
    owner_engine: Engine, chat_corpus: ChatCorpus
) -> None:
    u = chat_corpus.users
    # RLS is not in force for the superuser owner: without the app filter Bob sees everything.
    with user_session(owner_engine, u.bob) as s:
        assert "Alice private notes" in _titles(NoAppFilterSearch(CONFIG), s, u.bob, {u.sales})
    with user_session(owner_engine, u.bob) as s:
        bob = _titles(PgChunkSearch(CONFIG), s, u.bob, {u.sales})
    assert bob == {"Sales playbook", "Bob private notes"}


@pytest.mark.spec("013", "FR-002")
def test_rls_alone_hides_forbidden_documents(as_role: AsRole, chat_corpus: ChatCorpus) -> None:
    u = chat_corpus.users
    with as_role("rag_app", u.bob) as s:
        bob = _titles(NoAppFilterSearch(CONFIG), s, u.bob, {u.sales})
    assert bob == {"Sales playbook", "Bob private notes"}
    # A forged app filter (Bob claiming HR) cannot get past RLS.
    with as_role("rag_app", u.bob) as s:
        forged = _titles(PgChunkSearch(CONFIG), s, u.bob, {u.sales, u.hr})
    assert "Leave policy" not in forged and "Alice private notes" not in forged
    # Through the production Retriever, as rag_app: Alice sees HR and her own note only.

    @contextmanager
    def sessions(user_id: uuid.UUID) -> Iterator[Session]:
        with as_role("rag_app", user_id) as session:
            yield session

    retriever = Retriever(sessions, PgChunkSearch(CONFIG), BagOfWordsEmbedder(), CONFIG)
    alice = {d.title for d in retriever.list_documents(make_user(u.alice, [u.hr]))}
    assert alice == {"Leave policy", "Alice private notes"}


@pytest.mark.spec("013", "FR-008")
def test_document_chunks_ignore_ids_the_user_may_not_see(
    owner_engine: Engine, as_role: AsRole, chat_corpus: ChatCorpus
) -> None:
    """The overview asks for chunks by document id. An id the user may not see (here Alice's
    note, asked for by Bob) returns nothing, under each layer alone."""
    corpus, u = chat_corpus, chat_corpus.users
    wanted = [corpus.private[u.alice], corpus.sales_playbook, corpus.private[u.bob]]
    # App filter alone (owner: RLS not in force).
    with user_session(owner_engine, u.bob) as s:
        unfiltered = NoAppFilterSearch(CONFIG).document_chunks(
            s, make_user(u.bob, [u.sales]), wanted, 5
        )
    assert any(c.document_id == corpus.private[u.alice] for c in unfiltered)
    with user_session(owner_engine, u.bob) as s:
        app_only = PgChunkSearch(CONFIG).document_chunks(s, make_user(u.bob, [u.sales]), wanted, 5)
    # RLS alone (rag_app, no app filter), and a forged HR group under both layers.
    with as_role("rag_app", u.bob) as s:
        rls_only = NoAppFilterSearch(CONFIG).document_chunks(
            s, make_user(u.bob, [u.sales]), wanted, 5
        )
    with as_role("rag_app", u.bob) as s:
        forged = PgChunkSearch(CONFIG).document_chunks(
            s, make_user(u.bob, [u.sales, u.hr]), [*wanted, corpus.leave_policy], 5
        )
    for rows in (app_only, rls_only, forged):
        assert {c.document_id for c in rows} == {corpus.sales_playbook, corpus.private[u.bob]}
