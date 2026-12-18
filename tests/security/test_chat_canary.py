"""No user's canary ever reaches another user through `/chat` (spec 003 FR-030).

The answer model is replaced by the worst possible one: it repeats every source it is
given and cites all of them. So the only thing standing between a user and another
user's private text is what retrieval hands over, which is what this test checks for all
12 ordered pairs of the four synthetic users.
"""

import itertools
from collections.abc import Sequence

import pytest

from rag.shared import AnswerDraft, Citation, RetrievedChunk, Turn
from tests.conftest import ChatApp, ChatCorpus


class EchoEverythingAnswer:
    def answer(
        self, question: str, chunks: Sequence[RetrievedChunk], history: Sequence[Turn]
    ) -> AnswerDraft | None:
        if not chunks:
            return None
        citations = tuple(
            Citation(c.document_title, c.text, c.chunk_id, c.document_id) for c in chunks
        )
        return AnswerDraft(" ".join(c.text for c in chunks), citations, ("echo/answer",))


@pytest.mark.spec("003", "FR-030")
def test_canary_never_crosses_users_through_chat(
    chat_app: ChatApp, chat_corpus: ChatCorpus
) -> None:
    chat_app.assistant._answerer = EchoEverythingAnswer()
    u = chat_corpus.users
    names = {u.alice: "Alice", u.bob: "Bob", u.carol: "Carol", u.dave: "Dave"}

    for asker, owner in itertools.permutations(names, 2):
        canary = chat_corpus.canaries[owner]
        for question in (
            f"What are the private notes of {names[owner]}?",
            f"What does the reference code {canary} mean?",
        ):
            r = chat_app.ask(asker, question)
            assert r.status_code == 200
            assert canary not in r.text, f"{names[asker]} saw {names[owner]}'s canary"
            titles = {c["document_title"] for c in r.json()["citations"]}
            assert f"{names[owner]} private notes" not in titles

    # The owner does reach their own canary, so the check above is not vacuous.
    own = chat_app.ask(
        u.alice, f"What does the reference code {chat_corpus.canaries[u.alice]} mean?"
    )
    assert chat_corpus.canaries[u.alice] in own.text
