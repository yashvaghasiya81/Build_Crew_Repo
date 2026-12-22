"""Smoke tests for real OCR (spec 022). They need the `tesseract` binary, which the Docker image
has; without it they are skipped. Synthetic pictures only."""

import io

import pytest
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

from rag.ingestion.ocr import ocr_available
from rag.ingestion.parse import extract_text

pytestmark = pytest.mark.skipif(not ocr_available(), reason="tesseract is not installed")


def _picture(lines: list[str], fmt: str, *, ink: str = "black", paper: str = "white") -> bytes:
    image = Image.new("RGB", (1200, 700), paper)
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        draw.text((90, 90 + i * 110), line, fill=ink, font=ImageFont.load_default(size=52))
    out = io.BytesIO()
    image.save(out, fmt)
    return out.getvalue()


@pytest.mark.parametrize(("name", "fmt"), [("award.png", "PNG"), ("award.jpg", "JPEG")])
def test_certificate_image_is_read(name: str, fmt: str) -> None:
    lines = ["Certificate of Completion", "Awarded to Asha Example", "Safety Training 2026"]
    found = extract_text(name, _picture(lines, fmt))
    for line in lines:
        assert line in found


def test_subtitle_on_dark_picture_is_read() -> None:
    found = extract_text(
        "scene.png", _picture(["See you there"], "PNG", ink="white", paper="black")
    )
    assert "See you there" in found


def test_picture_inside_a_text_pdf_is_read() -> None:
    pdf = FPDF()
    pdf.set_font("Helvetica", size=12)
    pdf.add_page()
    pdf.cell(text="Quarterly training report.")
    pdf.image(io.BytesIO(_picture(["Forklift licence granted"], "PNG")), x=10, y=40, w=150)
    pdf.add_page()
    pdf.cell(text="Second page.")
    found = extract_text("report.pdf", bytes(pdf.output()))
    order = [found.find(t) for t in ("Quarterly", "Forklift licence granted", "Second page.")]
    assert -1 not in order and order == sorted(order), found
