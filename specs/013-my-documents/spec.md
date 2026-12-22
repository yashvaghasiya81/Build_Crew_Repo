# Feature Specification: "Which documents can I access?" and area overviews

**Feature Branch**: `013-my-documents`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: User description: "a user can ask which policies / documents they have access to, and the chatbot lists them."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See what I can ask about (Priority: P1)

A logged-in user asks "Which policies do I have access to?" (or "what documents can I see?") on the website,
in the CubexHR chatbot or in Telegram, and gets the list of document titles they may see, grouped by area.

**Why this priority**: users don't know what the assistant can answer for them; the list tells them.

**Independent Test**: Alice (HR) asks the question and gets the HR documents, the shared documents and her own
note, and nothing from IT, Sales, Finance or another user's note.

**Acceptance Scenarios**:

1. **Given** Alice (HR), **When** she asks "Which policies do I have access to?", **Then** the answer lists
   `leave-policy.pdf`, `remote-work.md`, `alice.md` and the other documents she may see, and no title she may not.
2. **Given** Dave (no groups), **When** he asks, **Then** he gets only the shared documents and his own note.
3. **Given** a user who may see no document, **When** they ask, **Then** they get "You don't have access to any
   documents yet."

### Edge Cases

- The question asks what a document *says* ("what is the leave policy?"): that stays the document route.
- Many documents: the list shows every visible title (no paging; the corpus is small).

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: WHEN the intent step labels a question `catalog` (the user asks which documents, policies or files
  they can access), THE SYSTEM SHALL answer with the titles of the documents that user may see, grouped by area,
  and SHALL make no other model call. — *Test*: `tests/unit/assistant/test_catalog_route.py` (smoke)
- **FR-002**: WHEN the document list is read, THE SYSTEM SHALL filter it by the user's id and groups in the app
  query AND run it as `rag_app` inside a `user_session`, so the `documents_acl` RLS policy also applies; each
  layer alone SHALL hide every document the user may not see. — *Test*:
  `tests/security/test_catalog_acl.py::test_app_filter_alone_hides_forbidden_documents`,
  `tests/security/test_catalog_acl.py::test_rls_alone_hides_forbidden_documents`
- **FR-003**: IF the user may see no document, THEN THE SYSTEM SHALL answer "You don't have access to any documents
  yet." — *Test*: smoke (FR-001 test)
- **FR-004**: WHEN the list is answered, THE SYSTEM SHALL pass it through the output guardrail like every other
  answer, SHALL NOT cache it, and SHALL record route and intent `catalog` in the audit log. — *Test*: smoke (FR-001 test)

- **FR-005**: IF only the local injection classifier flags a question and it no longer flags it once the
  business words `policy`/`policies` are swapped for `document`/`documents` (the classifier scored "Which policies
  do I have access to?" 1.0), THEN THE SYSTEM SHALL let the question through; the rule detectors SHALL still check
  the question as written. — *Test*:
  `tests/security/test_guardrail.py::test_business_word_overflag_is_rescored_but_real_injection_is_refused`

- **FR-006**: WHEN the list is written, THE SYSTEM SHALL show each document by a readable name, not its file
  name: no extension, no leading order number, dashes and underscores as spaces, words capitalised (known acronyms
  such as FAQ, HR, IT, VPN in capitals), and a private note as "Personal notes". — *Test*:
  `tests/unit/assistant/test_catalog_route.py`

- **FR-007**: WHEN the intent step labels a question `overview` (it asks about a whole area, e.g. "HR policies",
  "tell me about finance related policies") and the question names an area of the user's documents (HR, Finance,
  Sales, IT, Google Drive, private notes), THE SYSTEM SHALL give the answer model every document of that area the
  user may see (the first chunks of each, up to 12 documents), so no document of the area is left out; IF no area is
  named, THEN THE SYSTEM SHALL answer on the normal document route. — *Test*: `tests/unit/assistant/test_catalog_route.py`
- **FR-008**: WHEN chunks are read for chosen document ids, THE SYSTEM SHALL apply the app ACL filter AND RLS, so an
  id the user may not see returns nothing under each layer alone. — *Test*:
  `tests/security/test_catalog_acl.py::test_document_chunks_ignore_ids_the_user_may_not_see`
- **FR-009**: WHEN an answer is written, THE SYSTEM SHALL ask for plain, structured text (short paragraphs, one per
  relevant document starting with its title, no Markdown symbols, titles not file names), and Telegram SHALL end the
  answer with one "Sources:" line of readable document names instead of file names and raw excerpts. — *Test*: manual
  (answer style) + `tests/unit/telegram` (format)
- **FR-010**: WHEN a question is made only of plain "which documents/policies can I access" words
  (misspellings such as "policie's" included, at most 12 words, no other characters), THE SYSTEM SHALL answer it
  with the catalog list without the injection classifier, which scored such questions 1.0; any other question,
  including one naming another user or carrying an instruction, SHALL go through the normal input check.
  The guardrail SHALL also swap `access` for a neutral word before scoring. Test: `tests/unit/assistant/test_catalog_route.py`.
- **FR-011**: THE output guardrail SHALL NOT mask place names (Presidio `LOCATION`), which in company
  documents are business facts such as the Tier 1 cities of the travel policy; people's names, email addresses,
  phone numbers, ID, financial and secret values SHALL stay masked. Test: `tests/security/test_guardrail.py`.
- **FR-012**: WHEN a user asks about their own profile ("my profile", "personal details", "who am I",
  "which groups am I in"), THE SYSTEM SHALL answer in code with their company, group names, role and number of
  visible documents, read in their own session; WHEN they ask for "my (private/personal/own) notes", THE SYSTEM
  SHALL answer from their own notes through the overview route (ACL + RLS). The word "private" SHALL be swapped
  for a neutral word before the injection classifier scores a question. Test: `tests/unit/assistant/test_catalog_route.py`.
- **FR-013**: WHEN a signed-in user opens an empty chat, THE SYSTEM SHALL offer up to three example questions made
  from the names of documents that user may see (one per area in turn, private notes left out, checked by the
  output guardrail), so each company sees its own; IF there are none, THEN THE SYSTEM SHALL show no examples.
  — *Test*: `tests/security/test_catalog_acl.py::test_suggestions_never_name_a_forbidden_document`

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/`) |
|---|---|---|---|
| 3 | App-query ACL filter AND RLS on document reads | FR-002 | `test_catalog_acl.py::test_app_filter_alone_hides_forbidden_documents`, `test_catalog_acl.py::test_rls_alone_hides_forbidden_documents` |
| 5 | Guardrail checks input for prompt injection | FR-005: only an over-flagged business word is re-scored; real injections still refused. | `test_guardrail.py::test_business_word_overflag_is_rescored_but_real_injection_is_refused` |
| 3 | App filter AND RLS on the overview's chunk read | FR-008 | `test_catalog_acl.py::test_document_chunks_ignore_ids_the_user_may_not_see` |
| 3 | App filter AND RLS on the documents behind the example questions | FR-013 | `test_catalog_acl.py::test_suggestions_never_name_a_forbidden_document` |
| 6 | "No access" looks like "no data" | The list holds only visible titles; a forbidden document is simply absent (FR-002). | `test_catalog_acl.py::test_rls_alone_hides_forbidden_documents` |

Invariant 2 (cache) is respected by not caching the list (FR-004); invariants 1 and 4 are unchanged.

### Data Policy

- Data used by this feature: document titles, source ids and ACLs from `documents`; no document text.
- LLM calls made: only the existing intent call; the list itself is built in code.

### Key Entities

- **Visible document**: `source`, `source_id`, `title` of one document the user may see.

## Success Criteria *(mandatory)*

- **SC-001**: Each of alice, bob, carol and dave gets exactly the titles the database grants them.
- **SC-002**: The answer comes back in about the time of one intent call (no answer-model call).

## Assumptions

- Titles are not secret to the people who may read the document.
