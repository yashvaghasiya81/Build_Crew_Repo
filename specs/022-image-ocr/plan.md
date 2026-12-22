# Implementation Plan: Text in images (OCR)

**Branch**: `022-image-ocr` | **Date**: 2026-12-22 | **Spec**: [spec.md](./spec.md)

## Summary

`ingestion/ocr.py` already reads scanned PDFs with local tesseract. It gains two readers: one for image files and one
for the pictures in a PDF that has a text layer. `parse.py` routes to them; the upload form, the upload check and a
database constraint accept the new file types. Chunking, embedding, access lists and search are unchanged.

## Technical Context

**Language/Version**: Python 3.12, TypeScript (React)
**Primary Dependencies**: `pytesseract`, `pypdfium2` (already used); `pillow` (already installed through them, now
declared). `tesseract-ocr` is already in the Docker image.
**Storage**: Postgres (migration 0014: allowed upload file names)
**Testing**: light mode: `tests/security/test_image_ocr_security.py`, smoke `tests/integration/test_image_ocr_smoke.py`

## Constitution Check

| Principle | Status |
|---|---|
| Spec-driven, EARS, 3 files | Pass |
| Security invariants | Pass: recognised text enters the same pipeline, ACL and RLS as any document |
| Data policy | Pass: OCR is local, no model call added |
| Light testing | Pass |

## Decisions

- **Local tesseract, not a vision model**: images stay on the machine and no quota is used. A vision model reads hard
  pictures better, but would send the image out; it can be added later behind `configs/models.yaml`.
- **Clean-up before reading**: apply the photo's rotation, put transparency on white, grey, enlarge small pictures (up to 4×), full
  contrast.
- **Two layouts**: a normal page read first; if it finds under 20 characters, a scattered-text read (subtitles, signs).
- **Drop words below 40% confidence**: artwork otherwise yields nonsense words that would pollute search.
- **PDF pictures are best effort**: a failure never loses the PDF's own text (nothing that worked before may break).
- **Skip a picture that adds under 20% new words**: a scan with a hidden text layer would otherwise be stored twice.
- **Limits**: 40 million pixels per image, checked from the header; 50 pictures and 180 s per PDF, below the worker's
  600 s job limit.

## Data model

Migration `0014_image_uploads`: the `document_uploads.filename` check also allows `png`, `jpg` and `jpeg`. Downgrade
restores the old check as `NOT VALID`, so stored image uploads are kept. Run it on the directory database and on every
tenant database.

## Interfaces

- `rag.ingestion.ocr.ocr_image(data) -> str`: raises `ParseError` for a bad image; "" when OCR is not installed.
- `rag.ingestion.ocr.picture_texts(data, page_texts) -> list[str]`: one entry per page; never raises.
- `rag.ingestion.parse.DOCUMENT_SUFFIXES` gains `.png`, `.jpg`, `.jpeg` (also for local folders, Drive and OneDrive).
- `POST /admin/documents` accepts the same types.

## How to verify

1. `uv run pytest tests/security/test_image_ocr_security.py tests/integration/test_image_ocr_smoke.py -q` (the smoke
   tests are skipped without `tesseract`).
2. `uv run --env-file .env alembic upgrade head`, and the same for each tenant database, **before** using the upload.
3. `docker compose up -d --build worker api web`.
4. Admin → Documents: upload a certificate `.png` for one user → `ingested`; that user asks about it and gets a cited
   answer; another user gets the "no data" reply.
