"""Source file bytes -> plain text (spec 002, FR-013 - FR-015).

PDF (pypdf) and UTF-8 text (.txt, .md). Anything else, and any file that cannot be
read, raises `ParseError`; the caller turns that into a `SkipReason`, never into a
message that could carry document text into a log (FR-041).
"""

import io
import logging
from pathlib import PurePosixPath

from pypdf import PdfReader

# pypdf logs recoverable PDF problems; keep them out of ingestion logs.
logging.getLogger("pypdf").setLevel(logging.ERROR)

PDF_SUFFIXES = frozenset({".pdf"})
TEXT_SUFFIXES = frozenset({".txt", ".md"})
DOCUMENT_SUFFIXES = PDF_SUFFIXES | TEXT_SUFFIXES


class ParseError(Exception):
    """The file is unsupported or cannot be turned into text."""


def suffix(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def extract_text(path: str, data: bytes) -> str:
    """The file's text in reading order; PDF pages are joined with a newline."""
    ext = suffix(path)
    if ext in PDF_SUFFIXES:
        return _pdf_text(data)
    if ext in TEXT_SUFFIXES:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise ParseError("not UTF-8") from None
    raise ParseError("unsupported type")


def _pdf_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ParseError("encrypted PDF")
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except ParseError:
        raise
    except Exception:  # noqa: BLE001
        # pypdf raises many exception types for damaged files (PdfReadError, ValueError,
        # KeyError, struct errors, ...); none may escape with its message, which can
        # quote file content.
        raise ParseError("unreadable PDF") from None
