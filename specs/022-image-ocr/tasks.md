# Tasks: Text in images (OCR)

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode.

## Phase 1: Foundational

- [X] T001 Migration `src/rag/shared/db/migrations/versions/0014_image_uploads.py`; declare `pillow` in `pyproject.toml`

## Phase 2: User Story 1 - Ask about an uploaded image (P1)

- [X] T002 [US1] `ocr_image` in `src/rag/ingestion/ocr.py`; route image types in `src/rag/ingestion/parse.py`
- [X] T003 [US1] Accept PNG and JPG in `src/rag/admin/service.py` and `frontend/website/src/admin/AdminPage.tsx`
- [X] T004 [US1] Security tests FR-003, FR-004 in `tests/security/test_image_ocr_security.py`

## Phase 3: User Story 2 - Pictures inside a PDF (P1)

- [X] T005 [US2] `picture_texts` in `src/rag/ingestion/ocr.py`; add it per page in `src/rag/ingestion/parse.py`
- [X] T006 [US2] Smoke tests with real tesseract in `tests/integration/test_image_ocr_smoke.py`

## Phase 4: Polish

- [X] T007 Tests that used `.png` as the unsupported example now use `.bmp`; docs and specs 002, 008, 017
- [X] T008 Full suite with the test database (OCR smoke tests skipped: no tesseract on that PC)
- [ ] T010 Run `tests/integration/test_image_ocr_smoke.py` where `tesseract` is installed; none may be skipped
- [ ] T009 Live: migrate every database, rebuild, upload a certificate and ask about it
