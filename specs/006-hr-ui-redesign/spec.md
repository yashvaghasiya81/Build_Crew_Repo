# Feature Specification: HR assistant UI/UX redesign (website and widget, one shared look)

**Feature Branch**: `002-ingestion` (current branch; no branch of its own)

**Created**: 2026-12-18

**Status**: Implemented

**Input**: User description: "HR assistant UI/UX redesign for both chat frontends (frontend/website
and frontend/widget) with one shared look. Audience: company employees asking HR questions
(policies such as leave and travel, and their own leave records). The website becomes a
real-looking HR portal: a proper HR login page, then a chat page that looks like a real product.
The widget gets the same palette, type scale, components and wording. A proposed design direction
is part of the spec for approval; no brand assets exist. Keep all existing security behavior.
Accessibility floor: WCAG AA contrast, visible focus, reduced motion, responsive to phones, dark
mode follows the system." Builds on spec 005 (chat frontends); behavior there stays unless changed
here.

**Changed by spec 007**: the name "Cubex HR" below is now "Cubegle Assistant" (website and chat panel), with neutral wording in `brand.ts`; the widget's demo page is now the CubexHR HRMS (spec 007).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Sign in to the HR portal (Priority: P1)

An employee opens the HR portal. Before signing in, the page tells them what it is (the HR help
desk), what they can ask (policies, their own leave) and that answers only use what they're
allowed to see, in the split layout of the owner's reference image. They sign in with their work email and password, with the browser's password
manager working, and if sign-in fails they are told exactly what to do, next to the form.

**Why this priority**: The login page is the portal's first impression and the gate to everything else.

**Independent Test**: Open the website on desktop and on a phone; sign in with a wrong password,
then the right one, using only the keyboard.

**Acceptance Scenarios**:

1. **Given** the portal is opened on a desktop, **When** the login page shows, **Then** it shows "Cubex HR", a "Welcome back" heading, the sign-in form with visible "Work email" and "Password" labels, and the indigo panel describing the assistant with a sample answer.
2. **Given** the sign-in form, **When** the employee uses the password manager or pastes the password, **Then** it works.
3. **Given** a wrong email or password, **When** they sign in, **Then** a message under the form says the email or password is wrong and to check both, the email stays filled in, and focus moves to the message.
4. **Given** the password field, **When** they press the show/hide control, **Then** the password is shown or hidden and the control says which.
5. **Given** a phone-width screen, **When** the login page shows, **Then** the form is fully usable without sideways scrolling and the portal intro sits above it.

---

### User Story 2 - Ask HR on a chat page that feels like a real product (Priority: P1)

After signing in, the employee sees an HR chat page: a top bar with the portal name, their account
and Log out; a greeting by name with example HR questions; a readable conversation column; a
question box at the bottom. Answers show their sources on request, can be copied, and errors can be
retried.

**Why this priority**: It is where the employee gets their answer; it must look trustworthy and be easy to read.

**Independent Test**: Sign in, click an example question, open the sources, copy the answer, ask a
question while the API is stopped and use Retry, log out.

**Acceptance Scenarios**:

1. **Given** a signed-in employee with no conversation yet, **When** the chat page shows, **Then** it greets them by the name part of their email and offers three example HR questions that ask themselves when clicked.
2. **Given** a question was sent, **When** the answer is pending, **Then** a typing indicator shows in the conversation and the send control cannot be used again until it arrives.
3. **Given** an answer with sources, **When** it shows, **Then** the sources are collapsed behind "Sources (n)", and expanding them shows each title, a "Policy document" or "Your records" tag and the excerpt.
4. **Given** a question failed, **When** the error shows, **Then** it says what happened and offers "Try again", which asks the same question.
5. **Given** the top bar, **When** the employee chooses Log out, **Then** they return to the login page and the conversation is gone.
6. **Given** a long conversation, **When** a new answer arrives, **Then** the page scrolls to it and the question box stays in view.

---

### User Story 3 - The widget looks and speaks like the portal (Priority: P2)

On any company page that hosts the chat widget, the panel uses the portal's colors, type sizes,
components and wording, so it is clearly the same HR help desk.

**Why this priority**: One recognizable HR assistant everywhere; the widget already works, so this is a visual alignment.

**Independent Test**: Put the website and the widget's demo page side by side, sign in on both,
ask the same question: same name, colors, tags, labels and messages.

**Acceptance Scenarios**:

1. **Given** the widget and the website, **When** both show an answer with sources, **Then** they use the same colors, tag names, button labels and error wording.
2. **Given** the widget's login, **When** it shows, **Then** it uses the same labels, show/hide control and error message as the website's login page.

---

### Edge Cases

- **Email without a readable name part** (e.g. `hr1@…`): the greeting falls back to "Hi there".
- **Very long answer or excerpt, or a long unbroken word or link**: wraps inside the column; no sideways scrolling.
- **Answer or excerpt contains markup**: shown as text (spec 005 FR-016 unchanged).
- **Clipboard unavailable**: no Copy control.
- **Sign-in expires mid-conversation**: back to the login page with a note that the session ended and to sign in again; conversation cleared.
- **Server unreachable at sign-in**: the message says the HR assistant can't be reached and to try again shortly, not that the password is wrong.
- **Text zoomed to 200 %**: everything still readable and usable; nothing overlaps.
- **Dark mode**: every color pair keeps AA contrast.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

**Shared look (website and widget)**

- **FR-001**: THE SYSTEM SHALL use the same color palette, type scale, spacing, components and wording in the website and the widget. — *Test*: manual / smoke
- **FR-002**: THE SYSTEM SHALL meet WCAG 2.2 AA contrast (4.5:1 for text, 3:1 for large text and control outlines) in light and dark mode. — *Test*: manual / smoke
- **FR-003**: THE SYSTEM SHALL show a visible focus indicator on every interactive control and keep a logical keyboard order. — *Test*: manual / smoke
- **FR-004**: THE SYSTEM SHALL follow the device's light/dark and reduced-motion settings. — *Test*: manual / smoke
- **FR-005**: THE SYSTEM SHALL make every control at least 44 × 44 px on touch screens and keep body text at least 16 px on phones. — *Test*: manual / smoke
- **FR-006**: THE SYSTEM SHALL label sources as "Policy document" (from documents) or "Your records" (from data tables). — *Test*: manual / smoke

**Login page (website; widget uses the same form)**

- **FR-007**: WHEN the login page shows on a screen at least 900 px wide, THE SYSTEM SHALL show the portal name, a welcome heading, the sign-in form and a panel describing the assistant with a sample answer; on narrower screens it SHALL show only the name, heading and form. — *Test*: manual / smoke
- **FR-008**: THE SYSTEM SHALL give the email and password fields visible labels, allow paste and password-manager autofill, and offer a show/hide password control. — *Test*: manual / smoke
- **FR-009**: IF sign-in is refused, THEN THE SYSTEM SHALL show, under the form, that the email or password is wrong, keep the email, clear the password and move focus to the message. — *Test*: manual / smoke
- **FR-010**: IF the server can't be reached at sign-in, THEN THE SYSTEM SHALL say the assistant can't be reached and to try again shortly. — *Test*: manual / smoke
- **FR-011**: WHILE sign-in is in progress, THE SYSTEM SHALL show it on the button and prevent a second submit. — *Test*: manual / smoke

**Chat page (website)**

- **FR-012**: WHILE signed in, THE SYSTEM SHALL show a top bar with the portal name, the signed-in email and a Log out control. — *Test*: manual / smoke
- **FR-013**: WHILE the conversation is empty, THE SYSTEM SHALL greet the employee by the name part of their email (or "Hi there") and offer three example HR questions, each asked when clicked. — *Test*: manual / smoke
- **FR-014**: THE SYSTEM SHALL show the conversation in one column no wider than about 75 characters per line, with the question box fixed at the bottom of the screen. — *Test*: manual / smoke
- **FR-015**: WHILE an answer is pending, THE SYSTEM SHALL show a typing indicator and prevent sending another question. — *Test*: manual / smoke
- **FR-016**: WHEN an answer has sources, THE SYSTEM SHALL show them collapsed behind "Sources (n)" and, when expanded, each title, tag (FR-006) and excerpt. — *Test*: manual / smoke
- **FR-017**: WHERE the browser allows clipboard access, THE SYSTEM SHALL offer a Copy control on each answer and confirm "Copied". — *Test*: manual / smoke
- **FR-018**: IF a question fails for a reason other than an ended session, THEN THE SYSTEM SHALL say what happened and offer "Try again", which asks the same question. — *Test*: manual / smoke
- **FR-019**: WHEN the user presses Enter in the question box, THE SYSTEM SHALL send the question, and WHEN they press Shift+Enter, add a new line. — *Test*: manual / smoke
- **FR-020**: IF the session ends (expired or invalid sign-in), THEN THE SYSTEM SHALL return to the login page, clear the conversation and say that the session ended. — *Test*: manual / smoke

**Kept unchanged** (spec 005): token in page memory only (FR-017), text never rendered as markup
(FR-016), logout/401 return to login (FR-018), origin allow-list (FR-019, FR-020), widget isolation
from host page styles (FR-003).

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

None of invariants 1 – 6 in `.claude/rules/security.md`: this is a visual and wording change in the
frontends; no server code, query or access rule changes. The frontend safeguards of spec 005
(FR-016 – FR-020) must keep holding; the source tag in FR-006 is derived from what the API already
returns and reveals nothing new.

### Data Policy

- Data used by this feature: none of its own; it displays answers from the existing chat route.
- LLM calls made: none.

### Key Entities *(include if feature involves data)*

- **Design tokens**: the named colors, type sizes, spacing and corner radii shared by both frontends.
- **Portal identity**: the portal name ("Cubex HR") and one-sentence description shown on login and in the top bar.

### Design Direction *(approved 2026-12-18)*

Subject: the company's HR help desk. Audience: every employee, at a desk or on a phone. Primary job:
a trustworthy answer about a policy or their own leave, with its source, in one question. The
owner supplied a reference image (`frontend/isp/`: a split login with the form on a white card and a
large rounded indigo panel); its layout and palette are followed, its brand and content are not.

- **Name**: "Cubex HR" (login page, top bar, widget header; changeable in one place).
- **Palette** (from the reference): Indigo `#3B3BE6` (primary: buttons, links, focus, the login
  panel, the employee's own questions), Ink `#16171D` (text), White `#FFFFFF` (card and input
  surfaces), Cloud `#F1F2F6` (page background), Line `#D9DBE3` (dividers), Field `#8A8FA0`
  (input outlines), Slate `#5F6370` (secondary text), Indigo tint `#ECECFD` (question bubbles,
  hover), Green `#1E7A4C` ("Your records" tag, "Copied"), Red `#B42318` (errors).
  Dark mode: background `#111218`, surface `#1B1C24`, text `#ECEDF3`, secondary `#A4A8B6`,
  primary `#9EA0FF`. All pairs measured at WCAG AA or better (lowest text pair 5.3:1).
- **Type**: one clean geometric sans for everything, as in the reference (Inter on the website,
  bundled with the site; no third-party font service; the widget uses the device's system sans at
  the same sizes to stay small). Scale 13 / 15 / 16 / 20 / 28 / 40 px; body line-height 1.55;
  headings weight 650, body 400, labels 500; sentence case.
- **Login layout** (from the reference): a white card on a Cloud background. Left half: Cubex HR
  logo mark and name top-left; centered "Welcome back" heading and "Sign in with your work email to
  ask HR." subtitle; labeled Work email and Password fields with an eye show/hide control;
  full-width indigo "Sign in" button; footer "© 2026 Cubex HR". Right half: a large rounded indigo
  panel with the headline "Answers to your HR questions, with the policy behind them.", one line of
  supporting text, and a preview of a sample answer (question, answer, "Policy document" source tag)
  in place of the reference's dashboard. Below 900 px wide the panel is hidden and the form fills
  the card; on phones the card fills the screen.
- **Left out from the reference on purpose**: "Remember me" (the sign-in must not survive a reload,
  spec 005 FR-017), "Forgot password", "Register" and Google/Apple sign-in (no such flows exist;
  accounts come from HR). They can be added when the API supports them.
- **Chat page**: the same white-on-Cloud surfaces: a white top bar (logo mark, "Cubex HR", the
  signed-in email with an initial avatar, "Log out"); one left-aligned column of about 720 px;
  answers as white rounded cards, the employee's questions as indigo-tint bubbles on the right;
  the question box docked at the bottom in a white rounded field with an indigo send button.
- **Motion**: only in response to the user (panel open, sources expand, typing dots); none when
  reduced motion is on.
- **Words**: plain verbs, sentence case. "Sign in", "Log out", "New chat", "Sources (n)", "Copy" →
  "Copied", "Try again". Errors say what happened and what to do, without apologizing.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A first-time employee signs in and asks their first question within 60 seconds of opening the portal.
- **SC-002**: 100 % of text and control color pairs meet WCAG AA in both light and dark mode.
- **SC-003**: Every login and chat action can be done with the keyboard alone.
- **SC-004**: No sideways scrolling and no overlapping content at 360 px wide or at 200 % text zoom.
- **SC-005**: Side by side, the website and widget use identical colors, tag names, button labels and error messages (0 differences in a review).
- **SC-006**: The widget stays a single file under 60 KB compressed.

## Assumptions

- No brand assets exist besides the reference image; the logo mark is a simple geometric mark drawn for Cubex HR, not taken from the reference.
- The portal name is "Cubex HR".
- The greeting uses the part of the email before "@", capitalized; no extra profile data is fetched.
- No conversation history across reloads, no streaming, English only (unchanged from spec 005).
- The website bundles its font file with the site; no third-party font or icon service is called.
- The widget's example questions and wording match the website's.
