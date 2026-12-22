# Subprocessors — DRAFT

> **Draft.** Keep this list current; customers get 30 days' notice of additions (see the DPA). Confirm each
> provider's terms, region and no-training commitments for the plan you buy.

| Subprocessor | Purpose | Data | Location |
|---|---|---|---|
| [Hosting provider, e.g. Hetzner / AWS / Azure] | servers, storage, backups | all service data | [region] |
| Google (Gemini API) | AI answers, intent detection | questions, relevant document passages | [region] |
| Groq | AI answers (fallback), SQL drafting | questions, relevant passages, table descriptions | [region] |
| Anthropic (optional, if enabled) | AI answers | questions, relevant passages | [region] |
| Telegram (optional channel) | delivering answers in Telegram | questions and answers of users who link Telegram | [region] |
| Google Drive / Microsoft OneDrive (optional connectors) | reading documents the customer connects | the connected documents | customer's tenant |

Note: in the current demo deployment only **synthetic** test data is processed (`DATA_MODE=synthetic`); free-tier AI
APIs must not receive real customer data.
