"""Fixtures for ingestion unit tests (spec 002): a fake embedder, so no model is loaded."""

from collections.abc import Callable

import pytest

from tests.ingestion_fakes import FakeEmbedder


@pytest.fixture
def fake_embedder() -> FakeEmbedder:
    """A 384-dim hash-vector embedder with `max_tokens=510`, one token per word."""
    return FakeEmbedder()


@pytest.fixture
def fake_embedder_factory() -> Callable[..., FakeEmbedder]:
    """`fake_embedder_factory(max_tokens=8)` builds a `FakeEmbedder` with a small window."""
    return FakeEmbedder
