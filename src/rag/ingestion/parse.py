"""Source file bytes -> plain text (spec 002 FR-013 - FR-015; spec 008 FR-017 - FR-018; spec 022).

PDF (pypdf, with OCR when a PDF has no text layer and for the pictures in one that has), UTF-8
text (.txt, .md), HTML (.html, .htm), Office files (.docx, .pptx, .xlsx) and images (.png,
.jpg, .jpeg, by OCR). Anything else, and any file that cannot be read, raises `ParseError`; the caller turns that into a `SkipReason`, never into a message
that could carry document text into a log (FR-041).
"""

import io
import logging
from html.parser import HTMLParser
from pathlib import PurePosixPath

from pypdf import PdfReader

from rag.ingestion.errors import ParseError
from rag.ingestion.ocr import ocr_image, ocr_pdf, picture_texts
from rag.ingestion.office import extract_office

# pypdf logs recoverable PDF problems; keep them out of ingestion logs.
logging.getLogger("pypdf").setLevel(logging.ERROR)

PDF_SUFFIXES = frozenset({".pdf"})
TEXT_SUFFIXES = frozenset({".txt", ".md"})
HTML_SUFFIXES = frozenset({".html", ".htm"})
OFFICE_SUFFIXES = frozenset({".docx", ".pptx", ".xlsx"})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg"})
DOCUMENT_SUFFIXES = PDF_SUFFIXES | TEXT_SUFFIXES | HTML_SUFFIXES | OFFICE_SUFFIXES | IMAGE_SUFFIXES
MAX_HTML_BYTES = 10 * 1024 * 1024

__all__ = ["DOCUMENT_SUFFIXES", "ParseError", "extract_text", "suffix"]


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
    if ext in HTML_SUFFIXES:
        return _html_text(data)
    if ext in OFFICE_SUFFIXES:
        return extract_office(ext, data)
    if ext in IMAGE_SUFFIXES:
        return ocr_image(data)
    raise ParseError("unsupported type")


def _pdf_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ParseError("encrypted PDF")
        pages = [page.extract_text() or "" for page in reader.pages]
    except ParseError:
        raise
    except Exception:  # noqa: BLE001
        # pypdf raises many exception types for damaged files (PdfReadError, ValueError,
        # KeyError, struct errors, ...); none may escape with its message, which can
        # quote file content.
        raise ParseError("unreadable PDF") from None
    if any(page.strip() for page in pages):
        # Spec 022 FR-002: each page's text, then what its pictures say (if anything new).
        pictures = picture_texts(data, pages)
        return "\n".join(
            f"{page}\n{picture}" if picture else page
            for page, picture in zip(pages, pictures, strict=True)
        )
    # No text layer: a scanned PDF. OCR runs locally; "" when tesseract is not installed.
    return ocr_pdf(data)


class _VisibleText(HTMLParser):
    """Collects text outside <script> and <style>."""

    _HIDDEN = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self._hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN and self._hidden:
            self._hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def _html_text(data: bytes) -> str:
    if len(data) > MAX_HTML_BYTES:
        raise ParseError("HTML too large")
    try:
        parser = _VisibleText()
        parser.feed(data.decode("utf-8"))
        parser.close()
    except UnicodeDecodeError:
        raise ParseError("not UTF-8") from None
    except Exception:  # noqa: BLE001 - parser errors can quote document text
        raise ParseError("unreadable HTML") from None
    return "\n".join(part.strip() for part in parser.parts if part.strip())
