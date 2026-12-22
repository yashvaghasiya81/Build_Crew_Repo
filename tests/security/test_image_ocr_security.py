"""Security tests for text read from images (spec 022). Synthetic files only."""

import struct
import uuid
import zlib
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from rag.ingestion.errors import ParseError
from rag.ingestion.parse import extract_text
from tests.conftest import IngestUsers

CANARY = "CANARY-SPEC022-4be1d07c"


def _png_claiming(width: int, height: int) -> bytes:
    """A few bytes that claim to be a `width` x `height` picture."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    pixels = zlib.compress(b"\x00" * 1024)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels)


@pytest.mark.spec("022", "FR-003")
def test_image_text_reaches_only_its_readers(
    monkeypatch: pytest.MonkeyPatch,
    ingest_users: IngestUsers,
    write_source: Callable[..., Any],
    run_sync: Callable[..., Any],
    as_role: Callable[[str, uuid.UUID | None], AbstractContextManager[Session]],
) -> None:
    """Invariant 3: the recognised text is stored like any document's. Bob, who may not read
    the image, sees through RLS exactly what he would see if it did not exist: nothing."""
    monkeypatch.setattr("rag.ingestion.parse.ocr_image", lambda data: f"Certificate {CANARY}")
    u = ingest_users
    entry = {"path": "certificate.png", "users": [u.alice_email], "groups": []}
    report = run_sync(
        write_source({"certificate.png": b"synthetic"}, {"version": 1, "documents": [entry]})
    )
    assert report.added == 1

    def seen_by(user: uuid.UUID | None) -> list[str]:
        with as_role("rag_app", user) as session:
            return list(session.execute(text("SELECT text FROM chunks")).scalars())

    assert any(CANARY in chunk for chunk in seen_by(u.alice))
    for other in (u.bob, None):
        assert not any(CANARY in chunk for chunk in seen_by(other))


@pytest.mark.spec("022", "FR-004")
def test_hostile_image_is_refused_without_quoting_it() -> None:
    """An oversized picture is refused from its header, before it is decoded; a file that is
    not really a PNG or JPEG is refused too, and its content is not in the error."""
    with pytest.raises(ParseError, match="too large"):
        extract_text("huge.png", _png_claiming(8000, 6500))
    with pytest.raises(ParseError):
        extract_text("bomb.png", _png_claiming(60000, 60000))
    for disguised in (b"GIF89a" + CANARY.encode(), b"%PDF-1.7 " + CANARY.encode()):
        with pytest.raises(ParseError) as caught:
            extract_text("fake.jpg", disguised)
        assert CANARY not in str(caught.value)
        assert caught.value.__suppress_context__
