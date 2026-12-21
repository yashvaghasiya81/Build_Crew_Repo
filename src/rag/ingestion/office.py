"""DOCX, PPTX and XLSX → plain text (spec 008, FR-015, FR-017).

Before any Office library sees a file, `_guard` reads the zip directory and rejects oversized,
over-compressed, too-many-part or too-deep files (zip-bomb guard). The libraries read values
only: formulas and macros are never evaluated, and external entities are not resolved (this
is checked by a test with a crafted file). Any failure becomes `ParseError` with no message.
"""

import io
import zipfile

from rag.ingestion.errors import ParseError

MAX_ZIP_ENTRIES = 1000
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MIN_RATIO_CHECK_BYTES = 1_000_000
MAX_PART_DEPTH = 10
MAX_PARTS = 500  # slides and sheets
MAX_SHEET_ROWS = 20_000


def _guard(data: bytes) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ParseError("not an Office file") from None
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise ParseError("too many parts")
    total = 0
    for info in infos:
        total += info.file_size
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ParseError("too large when expanded")
        if info.filename.count("/") > MAX_PART_DEPTH:
            raise ParseError("nested too deeply")
        if (
            info.compress_size
            and info.file_size > MIN_RATIO_CHECK_BYTES
            and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
        ):
            raise ParseError("compression ratio too high")
    # External entities are the main XML risk in Office files: a part that declares a DTD
    # or an entity is rejected outright, before any library parses it (FR-015).
    for info in infos:
        if info.filename.endswith((".xml", ".rels")):
            head = archive.read(info)
            if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
                raise ParseError("document declares entities")


def extract_office(ext: str, data: bytes) -> str:
    _guard(data)
    try:
        if ext == ".docx":
            return _docx(data)
        if ext == ".pptx":
            return _pptx(data)
        return _xlsx(data)
    except ParseError:
        raise
    except Exception:  # noqa: BLE001 - library errors can quote document text
        raise ParseError("unreadable Office file") from None


def _docx(data: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(lines)


def _pptx(data: bytes) -> str:
    from pptx import Presentation

    presentation = Presentation(io.BytesIO(data))
    lines: list[str] = []
    for slide in list(presentation.slides)[:MAX_PARTS]:
        for shape in slide.shapes:
            if shape.has_text_frame:
                lines.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    lines.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(lines)


def _xlsx(data: bytes) -> str:
    import openpyxl

    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    try:
        for sheet in list(workbook.worksheets)[:MAX_PARTS]:
            lines.append(str(sheet.title))
            for index, row in enumerate(sheet.iter_rows(values_only=True)):
                if index >= MAX_SHEET_ROWS:
                    break
                values = [str(v) for v in row if v is not None]
                if values:
                    lines.append(" | ".join(values))
    finally:
        workbook.close()
    return "\n".join(lines)
