"""Text extraction from source files (spec 002, FR-013, FR-014, FR-015).

`extract_text(path, data)` turns a PDF (via pypdf, pages joined with "\\n") or a UTF-8
`.txt`/`.md` file into text, and raises `ParseError` for anything it cannot or must not
read: an unsupported file type, a corrupt or encrypted PDF, or text that is not UTF-8.
The sync turns a `ParseError` into a skip, so other files keep being processed.

PDFs are built in the test with fpdf2; all text is synthetic.
"""

import itertools

import pytest
from fpdf import FPDF

from rag.ingestion.parse import ParseError, extract_text

PAGE_TEXTS = (
    "Alpha onboarding checklist for new starters.",
    "Bravo expense policy covers travel and meals.",
    "Charlie holiday calendar lists office closures.",
)


def _pdf(pages: tuple[str, ...], *, user_password: str | None = None) -> bytes:
    """A PDF with one line of text per page (an empty string gives a blank page)."""
    pdf = FPDF()
    pdf.set_font("Helvetica", size=12)
    for text in pages:
        pdf.add_page()
        if text:
            pdf.cell(text=text)
    if user_password is not None:
        pdf.set_encryption(owner_password="owner-secret", user_password=user_password)
    return bytes(pdf.output())


# --- FR-013: PDF and plain text are extracted in reading order ---------------------------


@pytest.mark.spec("002", "FR-013")
def test_pdf_and_text_are_parsed_to_text() -> None:
    text = extract_text("handbook/policies.pdf", _pdf(PAGE_TEXTS))

    positions = [text.find(page) for page in PAGE_TEXTS]
    assert all(pos >= 0 for pos in positions), text
    assert positions == sorted(positions)
    # Pages are joined with a newline, so one page's text never runs into the next one's.
    for earlier, later in itertools.pairwise(PAGE_TEXTS):
        between = text[text.find(earlier) + len(earlier) : text.find(later)]
        assert "\n" in between


@pytest.mark.spec("002", "FR-013")
def test_txt_file_is_decoded_as_utf8() -> None:
    original = "Café opening hours: 08:00–17:00.\nNaïve résumé tips — page 2.\n"

    assert extract_text("notes/cafe.txt", original.encode("utf-8")) == original


@pytest.mark.spec("002", "FR-013")
def test_md_file_is_decoded_as_utf8() -> None:
    original = "# Leave policy\n\n- Annual leave: 25 days\n- Ünïcode bullet ✓\n"

    assert extract_text("docs/leave.md", original.encode("utf-8")) == original


@pytest.mark.spec("002", "FR-013")
def test_extension_match_is_case_insensitive() -> None:
    # The connector classifies `.PDF`/`.TXT`/`.MD` as documents, so the parser must read them.
    assert extract_text("README.TXT", b"Upper-case extension text.") == (
        "Upper-case extension text."
    )
    assert extract_text("Guide.Md", b"# Mixed case") == "# Mixed case"
    assert PAGE_TEXTS[0] in extract_text("SCAN.PDF", _pdf(PAGE_TEXTS[:1]))


@pytest.mark.spec("002", "FR-013", "FR-020")
def test_pdf_without_text_gives_empty_text() -> None:
    assert extract_text("blank.pdf", _pdf(("", ""))).strip() == ""


# --- FR-014: unsupported file types are refused ------------------------------------------


@pytest.mark.spec("002", "FR-014")
@pytest.mark.parametrize(
    "path",
    ["images/logo.bmp", "reports/q3.docx", "archive.zip", "Makefile", "data/people.json"],
)
def test_unsupported_file_is_skipped(path: str) -> None:
    # The decision is made on the file type, not on whether the bytes happen to be text.
    with pytest.raises(ParseError):
        extract_text(path, b"Readable synthetic text that must still be refused.")


# --- FR-015: a supported file that cannot be parsed raises ParseError --------------------


@pytest.mark.spec("002", "FR-015")
def test_corrupt_pdf_raises_parse_error() -> None:
    with pytest.raises(ParseError):
        extract_text("broken.pdf", b"%PDF-1.7\nthis is not really a pdf \x00\xff\x13")


@pytest.mark.spec("002", "FR-015")
def test_truncated_pdf_raises_parse_error() -> None:
    whole = _pdf(PAGE_TEXTS)

    with pytest.raises(ParseError):
        extract_text("truncated.pdf", whole[: len(whole) // 3])


@pytest.mark.spec("002", "FR-015")
def test_encrypted_pdf_raises_parse_error() -> None:
    with pytest.raises(ParseError):
        extract_text("locked.pdf", _pdf(PAGE_TEXTS, user_password="reader-secret"))


@pytest.mark.spec("002", "FR-015")
@pytest.mark.parametrize("path", ["notes/latin1.txt", "notes/latin1.md"])
def test_non_utf8_text_raises_parse_error(path: str) -> None:
    with pytest.raises(ParseError):
        extract_text(path, "Café señor".encode("latin-1"))
