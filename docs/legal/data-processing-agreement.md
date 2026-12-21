# Data Processing Agreement (DPA) — DRAFT

> **Draft template, not legal advice.** Based on the structure of GDPR Art. 28. Review with a lawyer; attach the
> EU Standard Contractual Clauses where data leaves the EEA.

Between **[Customer]** (controller) and **[Company legal name]** (processor). Part of the Terms of Service.

## 1. Subject and duration
The processor processes personal data only to provide the AI assistant service, for the term of the agreement.

## 2. Nature and purpose; data and data subjects
- **Purpose**: answering authorised users' questions from Customer Data; access control; chat history; usage counts.
- **Data subjects**: the controller's employees and contractors who use the service; people named in Customer Data.
- **Data**: names, work email, group memberships, document content provided by the controller, questions and answers.
- **Special categories**: none intended. The controller does not upload them unless agreed in writing.

## 3. Processor obligations
1. Process only on the controller's documented instructions (these terms, the admin settings).
2. Ensure everyone with access is bound by confidentiality.
3. Apply the technical and organisational measures in Annex 1.
4. Use subprocessors only from the published list; give 30 days' notice of changes, during which the controller may
   object.
5. Help the controller answer data-subject requests and with security, breach and impact assessments.
6. Notify the controller of a personal-data breach without undue delay and within 48 hours of becoming aware.
7. At the end of the service, delete or return all personal data within 30 days, and delete backups within their
   7-day rotation, unless law requires keeping it.
8. Make available the information needed to show compliance and allow audits [once a year, 30 days' notice].

## 4. International transfers
[Where providers process data outside the EEA/UK: Standard Contractual Clauses / adequacy decision.]

## Annex 1 — Security measures
- Per-organisation isolation enforced in the application and by database row-level security.
- Per-user and per-group document permissions, checked in the application and in the database.
- Identity from the organisation's single sign-on (OpenID Connect, PKCE); roles and groups come from our database,
  never from the sign-in token.
- Generated database queries are read-only, limited to approved tables, and run with the asking user's permissions.
- Input and output guardrails for prompt injection and sensitive data.
- HTTPS for every connection; secrets kept out of source code; least-privilege database roles.
- Nightly backups kept 7 days; restores tested; health monitoring.
- Audit records without question text.

## Annex 2 — Subprocessors
See `subprocessors.md`.
