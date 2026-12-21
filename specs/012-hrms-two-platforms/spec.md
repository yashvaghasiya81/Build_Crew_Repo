# Feature Specification: Two platforms — Cubegle Assistant website and CubexHR HRMS with the chatbot inside

**Feature Branch**: `002-ingestion` (current branch; no branch of its own)

**Created**: 2026-12-18

**Status**: Implemented

**Input**: User description: "Two platforms in the frontend (frontend folder only, no API change).
(1) The website on :5173 becomes the company's own question-asking platform, renamed from 'Cubex HR'
to 'Cubegle Assistant': same sign-in and full-page chat. (2) The widget's demo page on :5174 is
replaced by a realistic-looking HRMS, 'CubexHR' (Cubegle Technologies HR workspace), dark, following
the owner's reference images `frontend/isp/HomePage.png` and `frontend/isp/profile.png`: an HRMS
sign-in page; after sign-in a Dashboard home page and a My profile page with avatar and the
employee's details. Name and email come from the signed-in user; all other HR data is fixed sample
content (no HR data exists in the system). The floating chatbot sits inside the HRMS and reuses
its sign-in (no second login). The chatbot stays embeddable on any site with its own login. Keep all
spec 010 safeguards." Builds on spec 010 (chat frontends) and spec 011 (shared look); behavior there
stays unless changed here.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Ask questions on the Cubegle Assistant website (Priority: P1)

An employee opens the company's own assistant website, signs in and asks questions in the full-page
chat. Everything works as in spec 011, but the platform is now called "Cubegle Assistant" and its
wording describes a company assistant (policies and the employee's own records), not an HR portal.

**Why this priority**: It is the company's main place to ask questions; the rename is small but visible everywhere.

**Independent Test**: Open :5173, check the name on the login page, browser tab and top bar; sign in and ask "What is our leave policy?".

**Acceptance Scenarios**:

1. **Given** the website is opened, **When** the login page shows, **Then** the name "Cubegle Assistant" appears on the page, in the browser tab and, after sign-in, in the top bar; "Cubex HR" appears nowhere.
2. **Given** a signed-in employee, **When** they ask a question, **Then** the chat works exactly as in spec 011 (sources, copy, try again, log out).

---

### User Story 2 - Sign in to the CubexHR HRMS and see my home page (Priority: P1)

An employee opens CubexHR, the company's HR workspace. They sign in with their work email and
password. They land on their Dashboard: a sidebar with the HR sections, a top bar with the page
title, date, their initials avatar and Log out, a greeting card with their name and avatar, and
today's attendance card. It looks like a real HR product, as in the owner's reference image.

**Why this priority**: The HRMS is the host page the chatbot lives in; without it there is nothing to embed into.

**Independent Test**: Open :5174, sign in as a seeded user, compare the Dashboard with `frontend/isp/HomePage.png`.

**Acceptance Scenarios**:

1. **Given** CubexHR is opened, **When** nobody is signed in, **Then** an HRMS sign-in page shows with "CubexHR", labeled Work email and Password fields and a Sign in button.
2. **Given** Arjun (`arjun@…`) signs in, **When** the Dashboard shows, **Then** it greets "Good morning / afternoon / evening, Arjun!" by the local time of day, with an "A" initials avatar, today's date and an employee line.
3. **Given** the Dashboard, **When** it is open, **Then** the attendance card shows a clock that ticks every second, the shift (09:00 – 18:00) with a progress bar, a Punch in button and the last 5 working days.
4. **Given** the employee clicks Punch in, **When** it is pressed, **Then** the card shows the punch-in time and the button becomes Punch out, for this page load only.
5. **Given** a sidebar item other than Dashboard and My profile, **When** it is chosen, **Then** a "Coming soon" page shows under the same sidebar and top bar.
6. **Given** a wrong password, **When** they sign in, **Then** the message says the email or password is wrong, the same as on the website.

---

### User Story 3 - See my profile (Priority: P2)

From the sidebar the employee opens My profile and sees an ID card (avatar initial, name,
designation, department, employee ID, joining month, employment type, phone), a Details panel and a
Projects panel, as in the owner's reference image.

**Why this priority**: It makes the HRMS feel real, but the chatbot does not depend on it.

**Independent Test**: Sign in, open My profile, compare with `frontend/isp/profile.png`.

**Acceptance Scenarios**:

1. **Given** Drashti (`drashti@…`) is signed in, **When** she opens My profile, **Then** the card and the Details panel show "Drashti" and her work email; the other fields show sample values.
2. **Given** My profile, **When** it is open, **Then** the sidebar marks My profile as the current page and the top bar title says "My profile".

---

### User Story 4 - Ask the assistant from inside CubexHR without signing in again (Priority: P1)

Inside CubexHR, the chat button sits in the bottom-right corner. Because the employee already signed
in to CubexHR, the chat panel opens straight to the conversation; there is no second login. Logging
out of CubexHR ends the chat too.

**Why this priority**: It is the point of the HRMS: the assistant where employees already work, with one sign-in.

**Independent Test**: Sign in to CubexHR, open the chat button, ask a question (no login form appears); log out and check the chat button is gone and nothing of the conversation remains.

**Acceptance Scenarios**:

1. **Given** an employee signed in to CubexHR, **When** they open the chat panel, **Then** it shows the conversation and example questions, not a login form.
2. **Given** a conversation in the panel, **When** the employee logs out of CubexHR, **Then** the chat panel and its conversation are gone and the sign-in page shows.
3. **Given** the CubexHR sign-in page, **When** nobody is signed in, **Then** no chat button shows.
4. **Given** the sign-in expires, **When** either CubexHR or the chat panel is told so by the API, **Then** both return to the CubexHR sign-in page with the session-ended message.
5. **Given** a site that adds the chatbot without handing it a sign-in, **When** the panel opens, **Then** it shows its own login form, as in spec 010.

---

### Edge Cases

- **Email without a readable name part** (e.g. `hr1@…`): greeting "Good evening!" without a name; avatar initial from the first letter of the email.
- **Page reload**: everything signs out (token in page memory only, spec 010 FR-017); punch-in state is lost.
- **Day changes while open, or the shift has ended**: the clock and the "shift ended" / "shift in progress" line follow the current time.
- **Chatbot script included twice in CubexHR**: one chat button only (spec 010).
- **Answer contains markup**: shown as text (spec 010 FR-016).
- **Phone width**: the sidebar collapses behind a menu button; cards stack; no sideways scrolling.
- **Sample data**: the HRMS never presents sample values as coming from the assistant or the database; the chatbot only answers from the API.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

**Cubegle Assistant website (:5173)**

- **FR-001**: THE SYSTEM SHALL name the website "Cubegle Assistant" on the login page, the browser tab and the top bar, and describe it as the company assistant for policies and the employee's own records. — *Test*: manual / smoke
- **FR-002**: THE SYSTEM SHALL keep the website's sign-in and chat behavior of spec 011 unchanged apart from the name and wording. — *Test*: manual / smoke

**CubexHR HRMS (:5174)**

- **FR-003**: WHILE nobody is signed in, THE SYSTEM SHALL show the CubexHR sign-in page with labeled Work email and Password fields, a show/hide password control and the spec 011 sign-in messages (refused, unreachable, session ended). — *Test*: manual / smoke
- **FR-004**: WHEN an employee signs in to CubexHR, THE SYSTEM SHALL show the Dashboard with a sidebar (Me: Overview, My profile, My projects, Holidays; Attendance: My attendance, Requests; Leave: My leave, Leave requests), a top bar (page title, today's date, initials avatar, role, Log out) and the employee's name from the signed-in email. — *Test*: manual / smoke
- **FR-005**: THE SYSTEM SHALL greet the employee on the Dashboard with "Good morning", "Good afternoon" or "Good evening" by the device's local time, followed by their name, beside an initials avatar. — *Test*: manual / smoke
- **FR-006**: THE SYSTEM SHALL show on the Dashboard today's attendance card: a clock updated every second, the shift times with a progress bar, a Punch in / Punch out control that records the time for the page load only, and the last 5 working days. — *Test*: manual / smoke
- **FR-007**: WHEN the employee opens My profile, THE SYSTEM SHALL show an ID card (initial avatar, name, designation, department, employee ID, joined, type, phone), a Details panel and a Projects panel, with the name and work email from the signed-in account. — *Test*: manual / smoke
- **FR-008**: WHEN the employee chooses a sidebar item that is not built, THE SYSTEM SHALL show a "Coming soon" page inside the same layout. — *Test*: manual / smoke
- **FR-009**: THE SYSTEM SHALL show all HR values other than name and email as fixed sample content, identical for every employee. — *Test*: manual / smoke
- **FR-010**: WHERE the screen is narrower than 900 px, THE SYSTEM SHALL hide the sidebar behind a menu control and stack the cards in one column. — *Test*: manual / smoke

**Chatbot inside CubexHR**

- **FR-011**: WHILE an employee is signed in to CubexHR, THE SYSTEM SHALL show the chat button and let the chat panel use that sign-in without asking to log in again. — *Test*: manual / smoke
- **FR-012**: WHILE nobody is signed in to CubexHR, THE SYSTEM SHALL not show the chat button. — *Test*: manual / smoke
- **FR-013**: WHEN the employee logs out of CubexHR, THE SYSTEM SHALL end the API session, remove the chat panel and clear its conversation. — *Test*: manual / smoke
- **FR-014**: IF the API reports an expired or invalid sign-in to either CubexHR or the chat panel, THEN THE SYSTEM SHALL sign out of both and show the CubexHR sign-in page with the session-ended message. — *Test*: manual / smoke
- **FR-015**: WHERE a page adds the chatbot without handing it a sign-in, THE SYSTEM SHALL show the chatbot's own login form as in spec 010. — *Test*: manual / smoke
- **FR-016**: THE SYSTEM SHALL name the assistant "Cubegle Assistant" in the chat panel header on every site. — *Test*: manual / smoke

**Kept unchanged** (spec 010): token in page memory only (FR-017), including the token handed from
CubexHR to the chatbot; text never rendered as markup (FR-016); logout/401 return to login (FR-018);
origin allow-list of :5173 and :5174 (FR-019, FR-020); widget isolation from host page styles (FR-003);
single embeddable chatbot file under 60 KB compressed (SC-005).

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

None of invariants 1 – 6 in `.claude/rules/security.md`: no server code, query or access rule
changes. The chatbot keeps sending the same signed-in user's token, so the API still decides what
each employee sees from the token's `sub`. The HRMS sample data is static page content and never
reaches the API or an LLM. The spec 010 browser safeguards (FR-016 – FR-020) keep holding; the token
handed to the chatbot lives in page memory only and is dropped on logout.

### Data Policy

- Data used by this feature: the signed-in email (already returned at sign-in); fixed, made-up sample HR values written in the page.
- LLM calls made: none new; the chatbot uses the existing chat route.

### Key Entities *(include if feature involves data)*

- **Platform identity**: "Cubegle Assistant" (website and chat panel) and "CubexHR — Cubegle Technologies HR workspace" (HRMS).
- **Host session**: the signed-in email and token CubexHR holds in page memory and hands to the chatbot.
- **Sample employee record**: fixed designation, department, employee ID, joining date, type, phone, manager, projects, attendance days.

### Design Direction

Follows the owner's reference images in `frontend/isp/` (HomePage.png, profile.png); layout and look
are followed, their sample people are replaced by the signed-in employee.

- **HRMS theme**: dark: page `#0E0F14`, panels `#1A1B23` with 24 px radius, lines `#2A2C37`, text `#ECEDF3`, secondary `#9A9EAD`, primary indigo `#6B5CFF` → `#4B3BE6` gradient for the avatar, punch button and ID card; green `#22C55E` for on-time and online dot, amber `#F5A524` for late. Inter, as on the website.
- **Sidebar**: CubexHR logo mark and "Cubegle Technologies / HR workspace" top; sections Me, Attendance, Leave; current item as a light pill; employee name and designation at the bottom.
- **Dashboard**: greeting card with large initials avatar and online dot; attendance card with big clock, shift progress, round Punch in button with a dial, Punched in / Punched out / Worked today tiles, last 5 working days as check/clock circles.
- **My profile**: indigo ID card with lanyard, initial avatar, four value tiles and phone; Details panel in two columns; Projects panel.
- **Chat panel**: unchanged look from spec 011, header "Cubegle Assistant".

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An employee signed in to CubexHR gets their first chatbot answer with 0 extra sign-ins.
- **SC-002**: After logging out of CubexHR, 0 parts of the conversation or chat button remain on screen.
- **SC-003**: "Cubex HR" appears 0 times on the website; "Cubegle Assistant" appears on its login page, tab and top bar.
- **SC-004**: Side by side with the reference images, the Dashboard and My profile show the same sections in the same places (reviewed by the owner).
- **SC-005**: No sideways scrolling on the HRMS at 360 px wide.
- **SC-006**: The chatbot stays a single file under 60 KB compressed.

## Assumptions

- All changes are in `frontend/`; the API, its allow-list (:5173, :5174) and the seeded users stay as they are.
- The HRMS replaces the chatbot's demo page on :5174; the chatbot is still built as one file that any site can add.
- The employee's name is the part of the email before "@", capitalized (as in spec 011); role shows "Employee".
- HR values (designation, department, ID, phone, manager, projects, attendance) are sample content until an HR data source exists.
- The HRMS uses the same sign-in API as the website; no single sign-on between :5173 and :5174 (different sites).
- The chatbot's example questions and wording stay as in spec 011.
