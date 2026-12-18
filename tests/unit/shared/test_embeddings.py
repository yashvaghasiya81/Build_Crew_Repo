"""Shared embedder (spec 002, FR-018, FR-019).

These tests load the real `BAAI/bge-small-en-v1.5` model (downloaded once into the Hugging Face
cache). Every test shares one module-scoped embedder so the model loads only once.
"""

import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from rag.shared.embeddings import Embedder, SentenceTransformerEmbedder, get_embedder

REPO_ROOT = Path(__file__).resolve().parents[3]
RAG_CONFIG = yaml.safe_load((REPO_ROOT / "configs" / "rag_config.yaml").read_text())
CONFIGURED_DIM: int = RAG_CONFIG["embedding"]["dim"]
# bge-small-en-v1.5 has max_seq_length 512; [CLS] and [SEP] take two of those positions.
MODEL_MAX_SEQ_LENGTH = 512

# Synthetic text only.
SAMPLE = "Employees accrue annual leave monthly; unused days carry over until March."
OTHER = "The cafeteria menu changes every Tuesday and includes vegetarian options."


@pytest.fixture(scope="module")
def embedder() -> Embedder:
    return get_embedder()


def _norm(vector: list[float]) -> float:
    return math.sqrt(sum(x * x for x in vector))


@pytest.mark.spec("002", "FR-018")
def test_configured_dimension_is_384() -> None:
    assert CONFIGURED_DIM == 384


@pytest.mark.spec("002", "FR-018")
def test_embedding_has_configured_dimension(embedder: Embedder) -> None:
    assert embedder.dim == CONFIGURED_DIM
    vectors = embedder.embed(["a", "b"])
    assert isinstance(vectors, list)
    assert len(vectors) == 2
    for vector in vectors:
        assert isinstance(vector, list)
        assert len(vector) == CONFIGURED_DIM
        assert all(isinstance(x, float) for x in vector)


@pytest.mark.spec("002", "FR-018")
def test_embeddings_are_l2_normalised(embedder: Embedder) -> None:
    for vector in embedder.embed([SAMPLE, OTHER, "x"]):
        assert _norm(vector) == pytest.approx(1.0, abs=1e-3)


@pytest.mark.spec("002", "FR-018")
def test_embed_preserves_input_order(embedder: Embedder) -> None:
    together = embedder.embed([SAMPLE, OTHER])
    alone_sample = embedder.embed([SAMPLE])[0]
    alone_other = embedder.embed([OTHER])[0]
    assert together[0] == pytest.approx(alone_sample, abs=1e-5)
    assert together[1] == pytest.approx(alone_other, abs=1e-5)


@pytest.mark.spec("002", "FR-019")
def test_same_text_gives_same_embedding(embedder: Embedder) -> None:
    first = embedder.embed([SAMPLE])[0]
    second = embedder.embed([SAMPLE])[0]
    assert first == second


@pytest.mark.spec("002", "FR-019")
def test_same_text_in_one_batch_gives_same_embedding(embedder: Embedder) -> None:
    first, second = embedder.embed([SAMPLE, SAMPLE])
    assert first == pytest.approx(second, abs=1e-6)


@pytest.mark.spec("002", "FR-019")
def test_different_text_gives_different_embedding(embedder: Embedder) -> None:
    sample, other = embedder.embed([SAMPLE, OTHER])
    assert sample != pytest.approx(other, abs=1e-3)


@pytest.mark.spec("002", "FR-019")
def test_get_embedder_returns_one_shared_instance(embedder: Embedder) -> None:
    assert get_embedder() is embedder
    assert get_embedder() is get_embedder()


@pytest.mark.spec("002", "FR-019")
def test_shared_embedder_is_sentence_transformer_embedder(embedder: Embedder) -> None:
    assert isinstance(embedder, SentenceTransformerEmbedder)


@pytest.mark.spec("002", "FR-019")
def test_embedder_is_exported_from_rag_shared() -> None:
    from rag import shared

    assert shared.Embedder is Embedder
    assert shared.SentenceTransformerEmbedder is SentenceTransformerEmbedder
    assert shared.get_embedder is get_embedder
    for name in ("Embedder", "SentenceTransformerEmbedder", "get_embedder"):
        assert name in shared.__all__


@pytest.mark.spec("002", "FR-018")
def test_max_tokens_fits_model_limit(embedder: Embedder) -> None:
    max_tokens: Any = embedder.max_tokens
    assert isinstance(max_tokens, int)
    assert not isinstance(max_tokens, bool)
    assert 0 < max_tokens <= MODEL_MAX_SEQ_LENGTH - 2


@pytest.mark.spec("002", "FR-018")
def test_token_offsets_are_increasing_non_overlapping_and_in_bounds(
    embedder: Embedder,
) -> None:
    offsets = embedder.token_offsets(SAMPLE)
    assert offsets
    previous_end = 0
    for start, end in offsets:
        assert isinstance(start, int)
        assert isinstance(end, int)
        assert 0 <= start < end <= len(SAMPLE)
        assert start >= previous_end
        previous_end = end


@pytest.mark.spec("002", "FR-018")
def test_token_offsets_exclude_special_tokens(embedder: Embedder) -> None:
    offsets = embedder.token_offsets(SAMPLE)
    # Special tokens ([CLS], [SEP]) map to empty (0, 0) spans; none may appear.
    assert all(end > start for start, end in offsets)
    # Every token span covers real text, never only whitespace.
    assert all(SAMPLE[start:end].strip() for start, end in offsets)


@pytest.mark.spec("002", "FR-018")
def test_token_offsets_cover_all_text(embedder: Embedder) -> None:
    pieces = "".join(SAMPLE[start:end] for start, end in embedder.token_offsets(SAMPLE))
    assert pieces == "".join(SAMPLE.split())


@pytest.mark.spec("002", "FR-018")
def test_token_offsets_are_not_truncated_for_long_text(embedder: Embedder) -> None:
    long_text = " ".join(f"word{i} policy section." for i in range(400))
    offsets = embedder.token_offsets(long_text)
    assert len(offsets) > embedder.max_tokens
    assert offsets[-1][1] == len(long_text)
    pieces = "".join(long_text[start:end] for start, end in offsets)
    assert pieces == "".join(long_text.split())


@pytest.mark.spec("002", "FR-018")
def test_token_offsets_of_empty_text_is_empty(embedder: Embedder) -> None:
    assert embedder.token_offsets("") == []
