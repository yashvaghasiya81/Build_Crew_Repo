"""OCR (spec 008 FR-018, spec 022): on this machine only, never a cloud service.

Three inputs: a scanned PDF (no text layer), an image file, and the pictures inside a PDF that
also has text. PDF pages and pictures are rendered with `pypdfium2` (a wheel, no poppler) and
read by the local `tesseract` binary through `pytesseract`. If the binary is not installed,
nothing is recognised: a scanned PDF or an image is then reported as `no_text`, and a PDF with
a text layer keeps that text.
"""

from __future__ import annotations

import hashlib
import io
import re
import shutil
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from rag.ingestion.errors import ParseError

if TYPE_CHECKING:
    from PIL import Image

MAX_PAGES = 50
RENDER_DPI = 300
PAGE_TIMEOUT_SECONDS = 60

# Spec 022. The pixel limit is checked before decoding: a tiny file can claim a huge picture.
IMAGE_FORMATS = ("PNG", "JPEG")
MAX_IMAGE_PIXELS = 40_000_000
MIN_WIDTH = 1500  # smaller pictures are enlarged (at most MAX_ENLARGE times)
MAX_ENLARGE = 4
MIN_CONFIDENCE = 40  # tesseract's 0-100 score per word; drops "words" seen in plain artwork
SPARSE_BELOW_CHARS = 20  # less than this from a normal read: try again as scattered text
LAYOUT_PAGE, LAYOUT_SPARSE = 3, 11  # tesseract page segmentation modes

# Pictures inside one PDF: bounded, so a file cannot hold the worker (its job limit is 600 s).
MAX_PICTURES = 50
MIN_PICTURE_SIDE = 40  # pixels; skips icons and rules
PICTURES_BUDGET_SECONDS = 180
NEW_WORDS_SHARE = 0.2  # a picture whose words are nearly all on the page adds nothing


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


def ocr_image(data: bytes) -> str:
    """Recognised text of one image file; "" when OCR is not installed (spec 022 FR-001).

    A damaged, disguised or oversized image raises `ParseError`, with or without OCR installed.
    """
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data), formats=IMAGE_FORMATS) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ParseError("image too large")
            image.load()
            if not ocr_available():
                return ""
            return _read(image, PAGE_TIMEOUT_SECONDS)
    except ParseError:
        raise
    except Exception:  # noqa: BLE001 - OCR errors can quote document text
        raise ParseError("OCR failed") from None


def picture_texts(data: bytes, page_texts: Sequence[str]) -> list[str]:
    """For each page, the text of its pictures that the page's own text does not already hold
    (spec 022 FR-002). Best effort: a picture that cannot be read is left out, never an error,
    because the PDF's own text is still good."""
    found = [""] * len(page_texts)
    if not ocr_available():
        return found
    deadline = time.monotonic() + PICTURES_BUDGET_SECONDS
    seen: set[bytes] = set()  # a logo repeated on every page is read once
    tried = 0
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as pdfium_c

        document = pdfium.PdfDocument(data)
        for index in range(min(len(document), len(page_texts), MAX_PAGES)):
            page = document[index]
            parts: list[str] = []
            for picture in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
                remaining = deadline - time.monotonic()
                if tried >= MAX_PICTURES or remaining <= 1:
                    return found
                try:
                    if not _worth_reading(picture):
                        continue
                    tried += 1
                    image = picture.get_bitmap(render=True).to_pil()
                    digest = hashlib.sha256(image.tobytes()).digest()
                    if digest in seen:
                        continue
                    seen.add(digest)
                    text = _read(image, min(PAGE_TIMEOUT_SECONDS, remaining))
                except Exception:  # noqa: BLE001, S112 - skip this picture, keep the rest
                    continue
                if _adds_words(text, page_texts[index]):
                    parts.append(text)
                    found[index] = "\n".join(parts)
    except Exception:  # noqa: BLE001 - keep what was read; the text layer is unaffected
        return found
    return found


def _worth_reading(picture: Any) -> bool:
    """Big enough to hold text, and small enough to render at its own resolution."""
    width, height = picture.get_px_size()
    if min(width, height) < MIN_PICTURE_SIDE:
        return False
    left, bottom, right, top = picture.get_bounds()
    shown_w, shown_h = abs(right - left), abs(top - bottom)
    if not shown_w or not shown_h:
        return False
    # The size pypdfium2 will render: a picture squashed almost flat would become enormous.
    if (width < height) != (shown_w < shown_h):
        width, height = height, width
    scale = max(width / shown_w, height / shown_h)
    return bool(shown_w * scale * shown_h * scale <= MAX_IMAGE_PIXELS)


def _adds_words(text: str, page_text: str) -> bool:
    """False for no text, and for a scan whose text layer already says the same."""
    words = re.findall(r"\w+", text.lower())
    if not words:
        return False
    known = set(re.findall(r"\w+", page_text.lower()))
    return sum(w not in known for w in words) / len(words) > NEW_WORDS_SHARE


def _read(image: Image.Image, timeout: float) -> str:
    ready = _prepare(image)
    text = _recognise(ready, LAYOUT_PAGE, timeout)
    if len(text) >= SPARSE_BELOW_CHARS:
        return text
    # Subtitles, signs and posters: a few words anywhere in the picture.
    sparse = _recognise(ready, LAYOUT_SPARSE, timeout)
    return max(text, sparse, key=len)


def _prepare(image: Image.Image) -> Image.Image:
    """Upright, on white, grey, large enough and with full contrast."""
    from PIL import Image, ImageOps

    ready: Image.Image = ImageOps.exif_transpose(image)  # phones store the rotation separately
    if ready.has_transparency_data:
        ready = ready.convert("RGBA")
        ready = Image.alpha_composite(Image.new("RGBA", ready.size, "white"), ready)
    ready = ready.convert("L")
    if ready.width < MIN_WIDTH:
        room = (MAX_IMAGE_PIXELS / (ready.width * ready.height)) ** 0.5
        factor = min(MIN_WIDTH / ready.width, MAX_ENLARGE, room)
        if factor > 1:
            ready = ready.resize((int(ready.width * factor), int(ready.height * factor)))
    return ImageOps.autocontrast(ready)


def _recognise(image: Image.Image, layout: int, timeout: float) -> str:
    """Tesseract's words, line by line, without the ones it is unsure of."""
    import pytesseract

    data = pytesseract.image_to_data(
        image,
        config=f"--psm {layout}",
        timeout=timeout,
        output_type=pytesseract.Output.DICT,
    )
    lines: dict[tuple[int, int, int], list[str]] = {}
    for i, word in enumerate(data["text"]):
        if word.strip() and float(data["conf"][i]) >= MIN_CONFIDENCE:
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            lines.setdefault(key, []).append(word.strip())
    return "\n".join(" ".join(words) for words in lines.values())
