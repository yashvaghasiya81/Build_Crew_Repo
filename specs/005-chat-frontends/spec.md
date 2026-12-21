# Feature Specification: Chat frontends (full-page website and embeddable chatbot widget)

**Feature Branch**: `002-ingestion` (built there; no branch of its own)

**Created**: 2026-12-18

**Status**: Implemented

**Backfill**: yes

**Input**: User description: "Two chat frontends. (1) The original full-page chat website (login,
ask, cited answers, logout). (2) An embeddable floating chatbot that any website adds with one
script tag, unaffected by the host page's styles: a chat button opens a panel with login, example
questions, a growing question box, typing indicator, collapsible sources, copy, retry, new chat and
logout; closing and reopening keeps the conversation for that page load; dark mode follows the
system. Both keep the token in memory only, show all text as literal text, and return to login on
logout or 401. The API's browser allow-list is a list of explicit origins." Written after the code
(backfill); it takes over spec 003 FR-059 and FR-060 and the frontend parts of 003 FR-046 – FR-050.

**Changed by spec 007**: the widget demo page on :5174 is now the CubexHR HRMS, which hosts the widget and hands it its sign-in (`data-host-session`); the website is named "Cubegle Assistant".

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Chat on the full-page website (Priority: P1)

An employee opens the company chat website, logs in with email and password, asks questions and
reads each answer with its sources. Logging out, or the sign-in expiring, returns them to the login
screen with the conversation gone.

**Why this priority**: It is the simplest way to use the assistant and the baseline the chatbot
widget builds on.

**Independent Test**: Open the website, log in as a seeded user, ask "What is our leave policy?",
see a cited answer, log out.

**Acceptance Scenarios**:

1. **Given** the website is open, **When** Alice logs in and asks "What is our leave policy?", **Then** she sees the answer with the document name and an excerpt.
2. **Given** a logged-in user, **When** they log out or their sign-in expires, **Then** the login screen shows and the conversation is cleared.

---

### User Story 2 - Ask from a chat button on any company website (Priority: P1)

A website owner adds one line to their pages. Visitors see a chat button in the bottom-right
corner; clicking it opens a chat panel over the page where they log in and ask questions. The panel
looks the same whatever the host page's design, and the host page looks unchanged.

**Why this priority**: It puts the assistant where people already work instead of on a separate site.

**Independent Test**: Add the script line to a plain page whose styles deliberately clash (large
fonts, red backgrounds), open the panel, log in and ask a question.

**Acceptance Scenarios**:

1. **Given** a page that includes the widget, **When** it loads, **Then** a chat button appears in the bottom-right corner and nothing else on the page changes.
2. **Given** the chat button, **When** the visitor clicks it, **Then** the chat panel opens with the login form focused; clicking it again, the close button or Escape closes the panel.
3. **Given** a host page with clashing styles, **When** the panel is open, **Then** its fonts, colors and sizes are the widget's own.
4. **Given** the site owner set a title, color or API address on the script line, **When** the widget loads, **Then** it uses them.

---

### User Story 3 - A friendly conversation in the chatbot (Priority: P2)

Inside the panel, the visitor gets help starting (example questions), sees that the assistant is
working, can open the sources only when they want them, copy an answer, retry after an error and
start over.

**Why this priority**: These make the chatbot easy to use but are not needed to get an answer.

**Independent Test**: Log in, click an example question, expand the sources, copy the answer, stop
the API and use Retry, then New chat.

**Acceptance Scenarios**:

1. **Given** an empty conversation, **When** the panel opens, **Then** three example questions show and clicking one asks it.
2. **Given** a question was sent, **When** the answer is pending, **Then** a typing indicator shows and the visitor can keep typing but cannot send again.
3. **Given** an answer with sources, **When** it shows, **Then** the sources are collapsed behind "Sources (n)"; expanding shows each title, a Document or Table tag and the excerpt.
4. **Given** a question failed, **When** the visitor clicks Retry, **Then** the same question is asked again.
5. **Given** a conversation, **When** the visitor closes and reopens the panel, **Then** the conversation and sign-in are still there; **When** they reload the page, **Then** they must log in again.
6. **Given** a conversation, **When** the visitor chooses New chat, **Then** the conversation is cleared and the next question starts a new conversation.

---

### User Story 4 - Only known sites can use the API from a browser (Priority: P1)

The operator lists the websites allowed to call the assistant from a browser (the chat website and
each site that hosts the widget). Any other site is refused.

**Why this priority**: Two frontends need two allowed origins, and the list must never become "any site".

**Independent Test**: `uv run pytest tests/security/test_chat_security.py -k widget_origin`.

**Acceptance Scenarios**:

1. **Given** the default configuration, **When** the website (:5173) or the widget demo page (:5174) calls the API, **Then** it is allowed; **When** any other origin calls, **Then** it is refused.
2. **Given** the allow-list contains `*`, **When** the API starts, **Then** it refuses to start.

---

### Edge Cases

- **Page includes the widget script twice**: only one chat button appears.
- **Script loaded before the page body exists**: the widget waits for the page and then appears.
- **Answer, follow-up or excerpt contains `<script>` or `<img onerror=…>`**: shown as text; nothing runs (FR-016).
- **Clipboard blocked or unavailable** (plain `http://` on a LAN address): the Copy button is not shown.
- **Sign-in expires mid-conversation** (API returns 401): login screen, conversation cleared (FR-018); no Retry offered.
- **Panel on a phone**: fills the screen; the header's close button replaces the chat button.
- **Invalid color on the script line**: ignored; the default color is used.
- **Widget fails to render**: a short "reload and sign in again" message shows instead of a broken panel.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

**Full-page website**

- **FR-001**: WHEN a user logs in on the website, THE SYSTEM SHALL let them ask questions in a full-page chat and show each answer with its citations (document name and excerpt). — *Test*: manual / smoke

**Embeddable chatbot widget**

- **FR-002**: WHEN a web page includes the widget script, THE SYSTEM SHALL show one chat button in the page's bottom-right corner that opens and closes the chat panel. — *Test*: manual / smoke
- **FR-003**: THE SYSTEM SHALL keep the widget's appearance independent of the host page's styles and SHALL not change the host page's appearance. — *Test*: manual / smoke
- **FR-004**: WHERE the script tag sets an API address, title or main color, THE SYSTEM SHALL use them in the widget. — *Test*: manual / smoke
- **FR-005**: WHEN the user closes and reopens the chat panel, THE SYSTEM SHALL keep the sign-in and the conversation, for that page load only. — *Test*: manual / smoke
- **FR-006**: WHILE the conversation is empty, THE SYSTEM SHALL show example questions, and WHEN one is clicked, ask it. — *Test*: manual / smoke
- **FR-007**: WHILE an answer is pending, THE SYSTEM SHALL show a typing indicator and SHALL not send another question. — *Test*: manual / smoke
- **FR-008**: WHEN an answer has citations, THE SYSTEM SHALL show them collapsed behind a "Sources (n)" control, each with its title, a Document or Table tag and, when expanded, its excerpt. — *Test*: manual / smoke
- **FR-009**: IF a question fails for any reason other than an expired sign-in, THEN THE SYSTEM SHALL show the error with a Retry control that asks the same question again. — *Test*: manual / smoke
- **FR-010**: WHEN the user chooses New chat, THE SYSTEM SHALL clear the conversation and start a new conversation session. — *Test*: manual / smoke
- **FR-011**: WHEN the user presses Enter in the question box, THE SYSTEM SHALL send the question, and WHEN they press Shift+Enter, add a new line. — *Test*: manual / smoke
- **FR-012**: WHEN the user presses Escape in the panel, THE SYSTEM SHALL close it and return focus to the chat button. — *Test*: manual / smoke
- **FR-013**: WHERE the screen is narrower than 480 px, THE SYSTEM SHALL show the panel full screen. — *Test*: manual / smoke
- **FR-014**: THE SYSTEM SHALL follow the device's light or dark setting and its reduced-motion setting. — *Test*: manual / smoke
- **FR-015**: WHERE the browser allows clipboard access, THE SYSTEM SHALL offer a Copy control on each answer that copies the answer text. — *Test*: manual / smoke

**Both frontends**

- **FR-016**: THE SYSTEM SHALL display answers, follow-up questions and excerpts as literal text, never as markup or script. — *Test*: manual / smoke
- **FR-017**: THE SYSTEM SHALL keep the sign-in token in page memory only, never in browser storage that survives a reload. — *Test*: manual / smoke
- **FR-018**: WHEN the user logs out or the API reports an expired or invalid sign-in, THE SYSTEM SHALL show the login screen and clear the conversation on screen. — *Test*: manual / smoke

**Browser access to the API**

- **FR-019**: IF a browser request comes from an origin that is not in the configured allow-list, THEN THE SYSTEM SHALL not allow it cross-origin. — *Test*: `tests/security/test_chat_security.py::test_only_widget_origin_is_allowed`
- **FR-020**: IF the configured allow-list is empty or contains a wildcard, THEN THE SYSTEM SHALL refuse to start. — *Test*: `tests/security/test_chat_security.py::test_only_widget_origin_is_allowed`

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

None of invariants 1 – 6 in `.claude/rules/security.md`: the frontends only display what the API
has already filtered, and send the token in the `Authorization` header. The browser-facing risks
are covered by FR-016 (no markup runs), FR-017 (no persisted token) and FR-019 – FR-020 (explicit
origin allow-list, tested in `tests/security/`).

### Data Policy

- Data used by this feature: none of its own; it shows answers from the existing `/chat` route.
- LLM calls made: none.

### Key Entities *(include if feature involves data)*

- **Widget settings**: what the site owner sets on the script line — API address, title, main color.
- **Allowed origins**: the list of website addresses that may call the API from a browser.
- **Conversation (on screen)**: the questions, answers and errors shown in one panel; lives only in page memory.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A site owner adds the chatbot to a page with one line of markup and one allow-list entry, in under 5 minutes.
- **SC-002**: A logged-in visitor gets their first answer with one click, by choosing an example question.
- **SC-003**: On a test page with deliberately clashing styles, 0 widget elements change font, color or size.
- **SC-004**: 0 scripts run when answers or excerpts contain markup, in both frontends.
- **SC-005**: The chatbot is a single file under 60 KB compressed.

## Assumptions

- Both frontends use the existing login and `/chat` API (spec 001, spec 003); no API change except the allow-list format.
- The allow-list defaults to the two local dev origins (website :5173, widget demo page :5174); production sites are added by configuration.
- Answers are not streamed; no history across page reloads; English only.
- Example questions are fixed in the widget's code (leave policy, leave balance, travel policy).
- The widget's demo host page stands in for a real company site during development.
- The full-page website keeps its original look; only the widget got the new design.
