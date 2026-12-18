"""Token-window chunking (spec 002, FR-016, FR-017).

`chunk_text(text, embedder, chunk_size=..., overlap=...)` cuts text into windows of
`min(chunk_size, embedder.max_tokens)` tokens that step by `size - overlap`, so consecutive
chunks share exactly `overlap` tokens. Each chunk is sliced straight out of the original text
(from the start of its first token to the end of its last token).

The fake embedder counts one token per whitespace-separated word, so token counts here are
plain word counts. Every word in the sample text is unique, which lets a test map each chunk
back to the exact token positions it covers.
"""

import itertools
from collections.abc import Callable

import pytest

from rag.ingestion.chunk import chunk_text
from tests.ingestion_fakes import FakeEmbedder

# Mixed separators, so a chunk that is rebuilt from words instead of sliced from the
# original text would not match.
_SEPARATORS = (" ", "\n", "  ", "\t", "\n\n", " \n ")


def _sample(n_tokens: int) -> str:
    words = [f"w{i:03d}" for i in range(n_tokens)]
    text = words[0]
    for i, word in enumerate(words[1:]):
        text += _SEPARATORS[i % len(_SEPARATORS)] + word
    return "  " + text + "\n"


def _token_spans(text: str) -> list[tuple[int, int]]:
    return FakeEmbedder().token_offsets(text)


def _token_range(text: str, chunk: str) -> tuple[int, int]:
    """[first, last] token indices of `chunk` within `text` (all words are unique)."""
    words = [text[s:e] for s, e in _token_spans(text)]
    chunk_words = chunk.split()
    first = words.index(chunk_words[0])
    last = first + len(chunk_words) - 1
    assert words[first : last + 1] == chunk_words, "chunk tokens are not contiguous"
    return first, last


def _assert_sliced_from_original(text: str, chunk: str) -> None:
    spans = _token_spans(text)
    first, last = _token_range(text, chunk)
    assert chunk == text[spans[first][0] : spans[last][1]]


# --- FR-016: no chunk is larger than the effective size ----------------------------------


@pytest.mark.spec("002", "FR-016")
@pytest.mark.parametrize(
    ("chunk_size", "max_tokens", "effective"),
    [
        (20, 8, 8),  # the model's window is the tighter limit
        (6, 50, 6),  # the configured size is the tighter limit
        (7, 7, 7),
    ],
)
def test_chunks_do_not_exceed_configured_size(
    fake_embedder_factory: Callable[..., FakeEmbedder],
    chunk_size: int,
    max_tokens: int,
    effective: int,
) -> None:
    embedder = fake_embedder_factory(max_tokens=max_tokens)
    text = _sample(100)

    chunks = chunk_text(text, embedder, chunk_size=chunk_size, overlap=2)

    assert len(chunks) > 1
    for chunk in chunks:
        assert 1 <= len(embedder.token_offsets(chunk)) <= effective
    # Windows are full-size; only the last one may be shorter.
    for chunk in chunks[:-1]:
        assert len(embedder.token_offsets(chunk)) == effective


@pytest.mark.spec("002", "FR-016")
def test_chunks_are_exact_slices_of_the_original(
    fake_embedder_factory: Callable[..., FakeEmbedder],
) -> None:
    text = _sample(60)

    chunks = chunk_text(text, fake_embedder_factory(max_tokens=9), chunk_size=9, overlap=3)

    assert chunks
    for chunk in chunks:
        assert chunk in text
        assert chunk == chunk.strip()
        _assert_sliced_from_original(text, chunk)


@pytest.mark.spec("002", "FR-016")
def test_chunks_cover_every_token_in_order(
    fake_embedder_factory: Callable[..., FakeEmbedder],
) -> None:
    text = _sample(53)

    chunks = chunk_text(text, fake_embedder_factory(max_tokens=10), chunk_size=10, overlap=4)

    ranges = [_token_range(text, c) for c in chunks]
    assert ranges[0][0] == 0
    assert ranges[-1][1] == 52
    starts = [first for first, _ in ranges]
    assert starts == sorted(starts)
    covered = {i for first, last in ranges for i in range(first, last + 1)}
    assert covered == set(range(53))


@pytest.mark.spec("002", "FR-016")
def test_text_shorter_than_size_is_one_chunk(
    fake_embedder_factory: Callable[..., FakeEmbedder],
) -> None:
    text = "  Short synthetic\nnote  about\tleave.\n"

    chunks = chunk_text(text, fake_embedder_factory(max_tokens=8), chunk_size=8, overlap=2)

    assert chunks == ["Short synthetic\nnote  about\tleave."]


@pytest.mark.spec("002", "FR-016", "FR-020")
@pytest.mark.parametrize("text", ["", "   ", "\n\t \n"])
def test_empty_text_gives_no_chunks(
    fake_embedder_factory: Callable[..., FakeEmbedder], text: str
) -> None:
    assert chunk_text(text, fake_embedder_factory(max_tokens=8), chunk_size=8, overlap=2) == []


# --- FR-017: consecutive chunks share exactly the configured overlap ---------------------


@pytest.mark.spec("002", "FR-017")
@pytest.mark.parametrize(("size", "overlap"), [(8, 3), (10, 1), (6, 5)])
def test_consecutive_chunks_share_configured_overlap(
    fake_embedder_factory: Callable[..., FakeEmbedder], size: int, overlap: int
) -> None:
    text = _sample(80)

    chunks = chunk_text(
        text, fake_embedder_factory(max_tokens=size), chunk_size=size, overlap=overlap
    )

    assert len(chunks) > 2
    ranges = [_token_range(text, c) for c in chunks]
    for (first_a, last_a), (first_b, last_b) in itertools.pairwise(ranges):
        shared = last_a - first_b + 1
        assert shared == overlap
        assert first_b == first_a + (size - overlap)
        assert last_b > last_a  # every chunk adds new text
    for earlier, later in itertools.pairwise(chunks):
        assert earlier.split()[-overlap:] == later.split()[:overlap]


@pytest.mark.spec("002", "FR-017")
def test_overlap_uses_effective_size_when_model_window_is_smaller(
    fake_embedder_factory: Callable[..., FakeEmbedder],
) -> None:
    text = _sample(40)

    chunks = chunk_text(text, fake_embedder_factory(max_tokens=6), chunk_size=50, overlap=2)

    ranges = [_token_range(text, c) for c in chunks]
    for (first_a, last_a), (first_b, _) in itertools.pairwise(ranges):
        assert last_a - first_a + 1 == 6
        assert last_a - first_b + 1 == 2


@pytest.mark.spec("002", "FR-017")
def test_zero_overlap_gives_adjacent_chunks(
    fake_embedder_factory: Callable[..., FakeEmbedder],
) -> None:
    text = _sample(30)

    chunks = chunk_text(text, fake_embedder_factory(max_tokens=7), chunk_size=7, overlap=0)

    ranges = [_token_range(text, c) for c in chunks]
    for (_, last_a), (first_b, _) in itertools.pairwise(ranges):
        assert first_b == last_a + 1
    assert ranges[-1][1] == 29


@pytest.mark.spec("002", "FR-017")
@pytest.mark.parametrize(
    ("chunk_size", "max_tokens", "overlap"),
    [
        (8, 8, -1),  # negative overlap
        (8, 8, 8),  # overlap equal to the size would never advance
        (8, 8, 9),
        (50, 6, 6),  # valid against chunk_size, but not against the effective size
    ],
)
def test_invalid_overlap_is_rejected(
    fake_embedder_factory: Callable[..., FakeEmbedder],
    chunk_size: int,
    max_tokens: int,
    overlap: int,
) -> None:
    embedder = fake_embedder_factory(max_tokens=max_tokens)

    with pytest.raises(ValueError):
        chunk_text(_sample(20), embedder, chunk_size=chunk_size, overlap=overlap)
