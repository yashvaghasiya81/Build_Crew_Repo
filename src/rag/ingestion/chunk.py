"""Text -> overlapping chunks measured in the embedding model's tokens (FR-016, FR-017).

Chunks are sliced from the original text by the tokenizer's character offsets, so their
text is exact, and they never exceed what the model can embed without truncation.
"""

from rag.shared.embeddings import Embedder


def chunk_text(text: str, embedder: Embedder, *, chunk_size: int, overlap: int) -> list[str]:
    size = min(chunk_size, embedder.max_tokens)
    if size <= 0:
        raise ValueError("chunk size must be positive")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap must be at least 0 and smaller than the chunk size")

    offsets = embedder.token_offsets(text)
    if not offsets:
        return []

    step = size - overlap
    chunks: list[str] = []
    for start in range(0, len(offsets), step):
        window = offsets[start : start + size]
        chunks.append(text[window[0][0] : window[-1][1]])
        if start + size >= len(offsets):
            break
    return chunks
