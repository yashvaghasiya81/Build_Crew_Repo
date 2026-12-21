"""OCR for scanned PDFs (spec 008, FR-018): on this machine only, never a cloud service.

Pages are rendered with `pypdfium2` (a wheel, no poppler) and read by the local `tesseract`
binary through `pytesseract`. If the binary is not installed, the scanned PDF yields no text
and is reported as `no_text`, the same as an empty PDF before this feature.
"""

import shutil

from rag.ingestion.errors import ParseError

MAX_PAGES = 50
RENDER_DPI = 300
PAGE_TIMEOUT_SECONDS = 60


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def ocr_pdf(data: bytes) -> str:
    """Recognised text of the first `MAX_PAGES` pages; "" when OCR is not installed."""
    if not ocr_available():
        return ""
    try:
        import pypdfium2 as pdfium
        import pytesseract

        document = pdfium.PdfDocument(data)
        pages: list[str] = []
        for index in range(min(len(document), MAX_PAGES)):
            image = document[index].render(scale=RENDER_DPI / 72).to_pil()
            pages.append(pytesseract.image_to_string(image, timeout=PAGE_TIMEOUT_SECONDS))
        return "\n".join(pages)
    except Exception:  # noqa: BLE001 - OCR errors can quote document text
        raise ParseError("OCR failed") from None
