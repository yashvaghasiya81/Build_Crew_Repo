# Implementation Plan: Two platforms — Cubegle Assistant website and CubexHR HRMS with the chatbot inside

**Branch**: `002-ingestion` | **Date**: 2026-12-18 | **Spec**: [spec.md](./spec.md)

<!--
  BUILD_CREW 3-FILE RULE: this folder holds ONLY spec.md, plan.md and tasks.md.
-->

## Summary

Rename the assistant to "Cubegle Assistant" in the shared `brand.ts` (website and chat panel), and
replace the widget's demo host page on :5174 with a CubexHR HRMS app: sign-in page, then a
Dashboard and a My profile page that follow the owner's reference images, with static sample HR
data and the signed-in employee's name. The HRMS loads the chatbot the way any host site would
(the same embed script), and hands it its in-memory sign-in through a small global API on the
embed script, opted into with a `data-host-session` attribute. Without that attribute the chatbot
behaves exactly as in spec 005. Frontend-only; no API, database or security-rule change.

## Technical Context

**Modules touched**: `frontend/website/src/` (brand.ts wording, index.html title),
`frontend/widget/` (brand.ts, embed.tsx host-session API, App.tsx host mode, index.html → HRMS,
new `src/hrms/`). No `src/rag/` change.

**New dependencies**: `@fontsource-variable/inter` in `frontend/widget` (HRMS page only, imported
by `src/hrms/main.tsx`; not part of `widget.js`). Already used by the website.

**Storage**: None.

**LLM tasks used**: None.

## Constitution Check

*GATE: must pass before tasks. Re-check after the design sections below.*

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | None of 1 – 6 touched. Spec 005 FR-016 – FR-020 keep holding: the token handed to the chatbot stays in JS memory (module variable + React state), never in storage or the DOM; all text stays React text nodes; a 401 from either side clears both; CORS allow-list unchanged (:5173, :5174). |
| II. Light testing | No new security invariant, so no new security test; `tests/security/test_chat_security.py` must still pass. Manual smoke per page (How to verify). |
| III. Spec-anchored | FR-001 – FR-016 each map to a task in tasks.md. |
| IV. Module boundaries | Python untouched. The HRMS (`src/hrms/`) talks to the chatbot only through the embed's global API, as an external site would; it reuses `api.ts`/`brand.ts`/`tokens.css` from the same project. |
| V. Data policy | Sample HR values are static page text, never sent to the API or an LLM. |

Re-check after design: passes; Complexity Tracking empty.

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Where the HRMS lives | `frontend/widget/index.html` + `src/hrms/` (dev host page on :5174) | Owner chose to replace the demo page; :5174 is already on the API allow-list and in docker-compose; `vite build` still builds only `src/embed.tsx` → `widget.js` | New `frontend/hrms` on :5175 (new allow-list origin = backend config change) |
| Handing the sign-in to the chatbot | Embed script exposes `window.BuildCrewWidget.setSession({token, email, onSignedOut})` / `clearSession()`; opted in with `data-host-session` on the script tag | Works for any host site, not only ours; token stays in memory; host owns logout | HRMS importing the widget's React component directly (only works in this repo); passing the token in a `data-` attribute (visible in the DOM) or `postMessage` (needs origin checks for no gain) |
| Host mode behavior | With `data-host-session`: no launcher until `setSession`; no login form; panel's Log out button hidden (host owns it); a 401 calls `onSignedOut()` and clears; `clearSession()` closes the panel and drops the conversation | FR-011 – FR-014 | Keeping the widget's own logout (two ways to sign out, could leave HRMS signed in) |
| HRMS sign-in | Reuses `api.ts` `login()`/`logout()` and the `TEXT` messages; name from the email (`greetingName`) | Same API and wording as both frontends; `/auth/me` adds nothing beyond the email | Calling `/auth/me` (extra request for the same data) |
| HR sample data | One `sample.ts` with fixed values (designation, department, EMP id, phone, manager, projects, last 5 days) | FR-009; easy to swap for an API later | Random per user (looks like real data, misleading) |
| Navigation | React state (`page`: dashboard / profile / coming-soon item), no router | Three views; no new dependency | react-router (dependency for 3 views) |
| HRMS styling | Plain page CSS `src/hrms/hrms.css`, dark palette from spec Design Direction, class prefix `hr-`; Inter via fontsource | Chatbot keeps its Shadow DOM, so the two can't clash | Reusing `tokens.css` light palette (reference is dark) |
| Assistant name | `PRODUCT_NAME = "Cubegle Assistant"` and neutral wording in `brand.ts`, still identical in both projects | FR-001, FR-016; keeps spec 006 SC-005 (identical files) | Separate names per frontend (breaks the identical-file rule) |

## Data model

None (no schema change). UI-only entities:

- **Host session** (embed.tsx module state): `{ token: string; email: string; onSignedOut?: () => void } | null`;
  listeners notified on change; set only by `setSession`, cleared by `clearSession` or a 401.
- **Sample employee** (`src/hrms/sample.ts`): `designation "ETL Developer"`, `department "ETL Development"`,
  `employeeId "EMP010"`, `joined "16 Jan 2023"`, `type "Full-time"`, `stage "Confirmed"`,
  `phone "+91 81603 94827"`, `dob "21 Apr 1999"`, `manager "Samim (EMP003)"`, `projects[]`
  (name, role, status), `shift {start "09:00", end "18:00"}`, `lastDays[]` (Mon – Fri, on time / late).
- **HRMS session** (React state in `src/hrms/HrmsApp.tsx`): `token`, `email`, `notice`, `page`, `punchedIn: Date | null`, `punchedOut: Date | null`.

## Interfaces

- **API routes**: unchanged (`POST /auth/login`, `POST /auth/logout`, `POST /chat`).
- **Embed script tag**: existing `data-api-url`, `data-title`, `data-primary-color`; new
  `data-host-session` (presence = host mode).
- **Global** `window.BuildCrewWidget`:
  - `setSession(s: { token: string; email: string; onSignedOut?: () => void }): void`
  - `clearSession(): void`
- **brand.ts** (both projects, identical): `PRODUCT_NAME = "Cubegle Assistant"`; `TEXT` wording
  neutral (no "HR" in the assistant's own text); `greetingName` exported unchanged.

## How to verify

1. `cd frontend/widget && npm install && npm run build` (exit 0; `dist/widget.js` under 60 KB gzip);
   `cd ../website && npm run build` (exit 0).
2. `diff frontend/website/src/brand.ts frontend/widget/src/brand.ts` and the same for `tokens.css`: no output.
3. Start the API (`docker compose up postgres redis api`) and both dev servers.
4. http://localhost:5173: "Cubegle Assistant" on login, tab and top bar; sign in, ask a question (FR-001, FR-002).
5. http://localhost:5174: CubexHR sign-in, no chat button; wrong password message; sign in →
   Dashboard (greeting by time and name, avatar, ticking clock, punch in/out, last 5 days);
   My profile matches `frontend/isp/profile.png`; another sidebar item → Coming soon (FR-003 – FR-010, FR-012).
6. Open the chat button: no login form, ask "What is our leave policy?" → cited answer; header "Cubegle Assistant" (FR-011, FR-016).
7. Log out of CubexHR → sign-in page, chat button and conversation gone (FR-013). For FR-014, sign in,
   then restart the API with a different JWT signing secret and ask → both return to sign-in with
   the session-ended note.
8. A plain page with the script tag and no `data-host-session` → widget shows its own login (FR-015).
9. Resize to 360 px: sidebar behind the menu button, cards stacked, no sideways scroll (FR-010).
10. `uv run pytest tests/security tests/unit/test_spec_structure.py tests/unit/test_spec_coverage.py -q`.

## Source layout

```text
frontend/website/src/brand.ts          # Cubegle Assistant wording (identical to widget's)
frontend/website/index.html            # <title>Cubegle Assistant</title>
frontend/widget/
├── index.html                         # CubexHR HRMS host page: hrms entry + embed script (data-host-session)
└── src/
    ├── embed.tsx                      # + window.BuildCrewWidget host-session API
    ├── App.tsx                        # + host mode (no login form / launcher until session)
    ├── brand.ts                       # identical to website
    └── hrms/
        ├── main.tsx                   # mounts HrmsApp (+ Inter font)
        ├── HrmsApp.tsx                # session state, sign-in ↔ shell, hands session to the chatbot
        ├── SignIn.tsx  Shell.tsx  Dashboard.tsx  Profile.tsx  ComingSoon.tsx
        ├── icons.tsx  sample.ts
        └── hrms.css
```

## Complexity Tracking

None.
