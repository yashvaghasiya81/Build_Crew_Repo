# Feature Specification: Text in images (OCR)

**Feature Branch**: `022-image-ocr`

**Created**: 2026-12-22

**Status**: In Progress

**Input**: User description: "Make changes for OCR so that text in an image works too: a certificate, a subtitle, a
picture inside a PDF. Support JPG and PNG in the upload. Nothing in the current setup may break."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Ask about an uploaded image (Priority: P1)

An admin uploads a photo or scan of a certificate (`.png`, `.jpg`) in Admin → Documents and chooses who may read it.
Those people can ask about what is written on it and get a cited answer.

**Independent Test**: upload a certificate image for one user; that user asks who it was awarded to and gets the name
with the image as the source; another user gets the usual "no data" reply.

**Acceptance Scenarios**:

1. **Given** an image with readable text, **When** an admin uploads it, **Then** its status becomes `ingested` and its
   readers get cited answers from its text.
2. **Given** an image with no readable text, **When** it is uploaded, **Then** its status is `failed (no_text)`.

### User Story 2 - Pictures inside a PDF (Priority: P1)

A PDF has normal text and also a picture with words in it, for example a pasted certificate. Both are searchable.

**Independent Test**: ingest a PDF with a text paragraph and a picture; the stored text has the paragraph and the
picture's words, on the right page.

### Edge Cases

- A scan with a hidden text layer: the picture says what the page text already says, so it is not stored twice.
- The same logo on every page is read once.
- A picture in a PDF that cannot be read is left out; the PDF's own text is still ingested.
- OCR is not installed: an image is reported as `no_text`; a PDF keeps its own text, as before.
- PDFs ingested before this feature are unchanged, so the sync skips them; delete and upload one again to read its
  pictures.
- Out of scope: video files, handwriting, languages other than English, pictures inside Word or PowerPoint files, and
  images uploaded by users in the chat.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: WHEN a PNG or JPEG image is uploaded by an admin or found in a synced source, THE SYSTEM SHALL recognise
  its text on the company's machine and ingest it like any other document. — *Test*: smoke
  (`tests/integration/test_image_ocr_smoke.py`)
- **FR-002**: WHEN a PDF with a text layer has pictures, THE SYSTEM SHALL add each picture's recognised text after the
  text of its page, unless the page already holds those words; IF a picture cannot be read, THEN THE SYSTEM SHALL
  ingest the PDF without it. — *Test*: smoke
- **FR-003**: THE SYSTEM SHALL give text recognised in an image exactly the readers chosen for that file, so that to
  anyone else the file looks as if it does not exist. — *Test*:
  `tests/security/test_image_ocr_security.py::test_image_text_reaches_only_its_readers`
- **FR-004**: IF an image is damaged, is not really a PNG or JPEG, or has more than 40 million pixels, THEN THE SYSTEM
  SHALL refuse it before decoding it in full and report only a reason code. — *Test*:
  `tests/security/test_image_ocr_security.py::test_hostile_image_is_refused_without_quoting_it`
- **FR-005**: THE SYSTEM SHALL read at most 50 pictures per PDF and spend at most about 3 minutes on them. — *Test*:
  none (constants in `ocr.py`)

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 3 | Chunk filtering in the app AND the database | FR-003 | `test_image_ocr_security.py::test_image_text_reaches_only_its_readers` |
| 5 | Document text is untrusted data | unchanged: recognised text is quoted like any chunk | existing spec 003 tests |
| 6 | "No access" = "no data" | FR-003 | `test_image_ocr_security.py::test_image_text_reaches_only_its_readers` |

### Data Policy

OCR runs in the local `tesseract` binary; the picture never leaves the machine. At question time the recognised text
goes to the answer model like any chunk, so with free-tier models only synthetic images may be uploaded.

## Success Criteria *(mandatory)*

- **SC-001**: A clear certificate image is `ingested` within 30 seconds and its reader gets a cited answer.
- **SC-002**: Files of the types supported before give the same text as before, apart from added picture text in PDFs.

## Assumptions

- Printed English text. Decorative fonts and text over busy scenes may be read partly or not at all.
