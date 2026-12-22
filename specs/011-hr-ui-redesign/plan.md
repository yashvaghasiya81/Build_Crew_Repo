# Implementation Plan: HR assistant UI/UX redesign (website and widget, one shared look)

**Branch**: `002-ingestion` | **Date**: 2026-12-18 | **Spec**: [spec.md](./spec.md)

<!--
  BUILD_CREW 3-FILE RULE: this folder holds ONLY spec.md, plan.md and tasks.md.
-->

## Summary

Restyle both frontends as "Cubex HR" with one shared token set taken from the owner's reference
image (indigo on white/cloud, split login with a rounded indigo panel). The website gets a new
login page and a new chat page (top bar, greeting with example questions, answer cards with
collapsible sources, copy, try again, typing indicator, docked question box). The widget keeps its
behavior (spec 010) and takes the same tokens, labels, tags and messages. Frontend-only: no API,
database or security-rule change; spec 010's safeguards (memory-only token, text-only rendering,
401 → login, origin allow-list, widget style isolation) stay as they are.

## Technical Context

**Modules touched**: `frontend/website/` (rewritten UI), `frontend/widget/` (restyle + wording).
No `src/rag/` change.

**New dependencies**: `@fontsource-variable/inter` in `frontend/website` only (the Inter font
bundled with the site, so no third-party font service is called). The widget adds none.

**Storage**: None.

**LLM tasks used**: None.

## Constitution Check

*GATE: must pass before tasks. Re-check after the design sections below.*

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | None of 1 – 6 touched (spec table). Spec 005 FR-016 – FR-020 keep holding: answers stay React text nodes (no `dangerouslySetInnerHTML`, no markdown), token stays in React state, a 401 still clears state; CORS unchanged. |
| II. Light testing | No new security invariant, so no new security test; existing `tests/security/test_chat_security.py` must still pass. Manual smoke per page (How to verify). No Playwright/unit tests. |
| III. Spec-anchored | FR-001 – FR-020 each map to a task in tasks.md. |
| IV. Module boundaries | Python modules untouched. Frontend code stays inside each project folder; the two folders don't import each other (separate Docker build contexts). |
| V. Data policy | No data or model calls added. |

Re-check after design: passes; no violations, Complexity Tracking empty.

## Decisions

**2026-12-22**: the rows on visual direction, font and website layout, and the token values below, are replaced by the
"Folio" look (spec.md, Design Direction): blue `#1F55C4`, `@fontsource-variable/schibsted-grotesk` instead of Inter,
chat with a sidebar. New files: `Showcase.tsx` (website) and `folio.css` (identical in both projects).

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Visual direction | Follow the owner's reference image (`frontend/isp/`): indigo `#3B3BE6` primary, white cards on `#F1F2F6`, split login with rounded indigo panel; drop its brand, dashboard mock, SSO, "Remember me", "Forgot password", "Register" | Owner's brief wins (frontend-design skill); dropped parts have no backend flow or break spec 010 FR-017 | Plum palette first proposed (owner chose the reference instead) |
| Sharing the look | One `tokens.css` per project with identical content, variables declared on `:root, :host` so the same file works on the page (website) and inside the Shadow DOM (widget) | Each frontend is its own Docker build context, so a shared folder can't be imported; identical files are checked with `diff` | `frontend/shared/` imported via `../` (breaks the per-folder Docker builds); an npm workspace package (too much setup for one CSS file) |
| Font | Inter (variable) bundled in the website via `@fontsource-variable/inter`; widget uses the system sans stack at the same sizes | Matches the reference; no third-party font request; widget stays a single small file (fonts can't be declared inside a Shadow DOM without touching the host page) | Google Fonts link (third-party call); embedding the font in `widget.js` (+~100 KB) |
| Icons | Inline SVG components (`icons.tsx`), copied from the widget into the website; one stroke style | No icon library dependency; consistent stroke | Icon font or package (extra dependency) |
| Logo mark | Simple geometric SVG drawn for Cubex HR (rounded square with a cut "C") | Reference's mark belongs to another brand | Reusing the reference's mark |
| Login errors | `api.login` distinguishes refused (HTTP 401/400) from unreachable (network failure, 5xx) by error class | FR-009 vs FR-010 need different messages | One generic "login failed" (current) |
| Session-ended notice | App keeps a one-shot `notice` string set by `onUnauthorized`, shown above the login form | FR-020; no storage involved | Query-string flag (survives reloads, leaks into history) |
| Greeting name | Email part before `@`, first segment split on `.`/`_`/`-`, capitalized; if it has digits or is empty → "Hi there" | FR-013 without fetching profile data | Calling a profile API (none exists) |
| Source tag | `citation.kind === "table"` → "Your records", else "Policy document" | FR-006; the API already sends `kind` | Showing route names ("vector", "sql") |
| Website layout | Login: CSS grid two columns ≥ 900 px, one column below; chat: full-height flex column, top bar, scrolling message list, composer docked at the bottom of a 720 px column | FR-007, FR-014; no layout library | Sidebar layout (owner didn't ask for it) |

## Data model

None (no schema change). UI-only entities:

- **Design tokens** (`frontend/*/src/tokens.css`): `--c-primary #3B3BE6`, `--c-on-primary #FFF`,
  `--c-ink #16171D`, `--c-surface #FFF`, `--c-page #F1F2F6`, `--c-line #D9DBE3`,
  `--c-field #8A8FA0`, `--c-muted #5F6370`, `--c-tint #ECECFD`, `--c-good #1E7A4C`,
  `--c-bad #B42318`; dark overrides under `prefers-color-scheme: dark` (`#111218`, `#1B1C24`,
  `#ECEDF3`, `#A4A8B6`, `#9EA0FF`); type sizes `--t-xs 13px … --t-2xl 40px`; radii
  `--r-sm 8px --r-md 12px --r-lg 20px`; spacing on a 4 px scale.
- **Portal identity**: `PRODUCT_NAME = "Cubex HR"` in one constant per project (`src/brand.ts`);
  the widget's `data-title` still overrides it.
- **On-screen conversation**: unchanged message union (user / assistant / error) from spec 010.

## Interfaces

- **API routes**: unchanged (`POST /auth/login`, `POST /auth/logout`, `POST /chat`).
- **`api.ts`** (both projects): `login()` throws `LoginRefused` for a refused sign-in and
  `ServiceUnavailable` for network failure or 5xx; `chat()` and `Unauthorized` unchanged.
- **Widget script tag**: unchanged attributes (`data-api-url`, `data-title`,
  `data-primary-color`); default title becomes "Cubex HR".
- **Files / formats**: `tokens.css` identical in both projects; `brand.ts` exports
  `PRODUCT_NAME`, `EXAMPLE_QUESTIONS`, `sourceLabel(kind)`, `greetingName(email)`, and the shared
  message strings.

## How to verify

1. `cd frontend/website && npm install && npm run build`; `cd ../widget && npm run build`
   (both exit 0; widget prints `dist/widget.js` under 60 KB gzip, SC-006).
2. `diff frontend/website/src/tokens.css frontend/widget/src/tokens.css` and the same for
   `brand.ts`: no differences (FR-001, SC-005).
3. Start the API (`WIDGET_ORIGIN` includes :5173 and :5174) and both dev servers
   (`npm run dev` in each folder).
4. Website http://localhost:5173 at 1440 px: split login matching the reference layout; wrong
   password → message under the form, email kept, focus on the message; stop the API → "can't be
   reached" message; sign in with only the keyboard (FR-007 – FR-011, SC-003).
5. Chat page: greeting by name, three examples; click one → typing dots → answer card; open
   "Sources (n)" → tags "Policy document"/"Your records"; Copy → "Copied"; stop the API and ask →
   "Try again" works after restart; Log out → login (FR-012 – FR-019).
6. Resize to 360 px and zoom text to 200 %: no sideways scroll, nothing overlaps; toggle OS dark
   mode and reduced motion (FR-002 – FR-005, SC-002, SC-004).
7. Widget http://localhost:5174: same colors, labels, tags and messages as the website (US3).
8. An answer containing `<script>`/`<img onerror>` (fake API from spec 010 checks) shows as text;
   `localStorage`/`sessionStorage` stay empty (spec 010 FR-016, FR-017).
9. `uv run pytest tests/security tests/unit/test_spec_structure.py tests/unit/test_spec_coverage.py -q`.

## Source layout

```text
frontend/website/src/
├── main.tsx          # entry (+ Inter font import)
├── App.tsx           # token/session state, notice, switches Login ↔ Chat
├── Login.tsx         # split login page
├── ChatPage.tsx      # top bar, greeting, messages, composer
├── api.ts  brand.ts  icons.tsx  tokens.css  styles.css
frontend/widget/src/
├── embed.tsx  App.tsx  Chat.tsx  ErrorBoundary.tsx
├── api.ts  brand.ts  icons.tsx  tokens.css  styles.css   # tokens.css, brand.ts identical to website
```

## Complexity Tracking

None.
