# Build_Crew — Team Setup Guide

One person hosts the shared Postgres + Redis (over WiFi); everyone else connects to it.
Pick the host before starting, and keep that machine on and connected during work sessions.

## 1. Prerequisites (every machine, including the host)

- Git
- Docker Desktop (installed and running)
- Claude Code CLI
- `uv` (Python package manager) and Node.js LTS — for local lint/type-check/tests; not
  required to run the app itself, since that happens inside Docker

## 2. Clone and configure (every machine)

```
git clone https://github.com/yashvaghasiya81/Build_Crew_Repo.git
cd Build_Crew_Repo
cp .env.example .env
```

Fill in your own Gemini / Groq / Anthropic API keys in `.env`. Never commit this file.

## 3. What's running in Docker

| Service | Image / build | What it is | Port |
|---|---|---|---|
| `postgres` | `pgvector/pgvector:pg16` | Postgres 16 with pgvector pre-installed. DB `rag_assistant`, user `rag_app`. Data persists in the `pgdata` volume. | 5432 |
| `redis` | `redis:7-alpine` | Semantic cache + task queue backend. No persistence — fine to lose on restart. | 6379 |
| `api` | built from repo `Dockerfile` (`python:3.12-slim` + `uv sync`) | FastAPI app (uvicorn with `--proxy-headers`, so logs show the client IP the gateway forwards). Bind-mounts `./src` and `./configs` so local edits apply live. | none (gateway: `/api`) |
| (no `worker` service) | — | The scheduled sync runs on the host: `uv run arq rag.ingestion.worker.WorkerSettings` (it needs `.env.ingest`, which no compose service may hold). | — |
| `web` | `frontend/website/Dockerfile` (Vite build + preview) | Cubegle Assistant: full-page chat website. Calls the API at the relative `/api`. | 127.0.0.1:5173 |
| `widget` | `frontend/widget/Dockerfile` | CubexHR HRMS with the embeddable chatbot inside (spec 012). Calls the API through the gateway (`/api` on its own :5174 entrance). | 5174 |
| `gateway` | `nginx:alpine` + `nginx/nginx.conf` | API gateway (spec 009), the one entry point: `/` → web, `/api/...` → api (prefix removed), `/telegram/webhook` → telegram-webhook. Per-IP limit, 1 MB body cap, 120 s timeout, security headers. JWT, per-user limit, CORS and ACLs stay in the API. | 80 |

`api` depends on `postgres`/`redis` in `docker-compose.yml`, so a plain `docker compose up`
starts everything together.

## 4. Host machine only

```
docker compose up postgres redis
```

- Allow inbound firewall rules for ports `5432` and `6379` on this machine
- Find your LAN IP: `ipconfig` → IPv4 address under the WiFi adapter — share it with the team
- Run DB migrations once, against this DB — not per person. This also creates the `rag_app`
  and `rag_reader` roles (no superuser rights, so row-level security applies to them):
  ```
  $env:MIGRATION_DATABASE_URL = "postgresql://rag_owner:changeme@localhost:5432/rag_assistant"
  $env:RAG_APP_PASSWORD = "changeme"
  uv run alembic upgrade head
  ```
- Database accounts: `rag_owner` is the superuser, for migrations and pgAdmin only. The app
  and teammates connect as `rag_app`, which sees no rows until a request sets its user.
- Seed synthetic data once (spec `002-ingestion`), against this DB.

The host can also run their own `api`/`web` locally with a plain `docker compose up`
(it reuses the same `postgres`/`redis` containers for its own dev work).

## 5. Everyone else's machine

Edit `.env`:
```
DATABASE_URL=postgresql://rag_app:changeme@<host-LAN-IP>:5432/rag_assistant
REDIS_URL=redis://<host-LAN-IP>:6379/0
```

Then:
```
docker compose up --no-deps api web
```
(`--no-deps` stops Compose from also starting your own local `postgres`/`redis`.)

**Before relying on this**, sanity-check the connection from a non-host machine:
```
psql -h <host-LAN-IP> -p 5432 -U rag_app
```
If it hangs, the WiFi likely has client/device isolation enabled — fall back to a managed
cloud Postgres (e.g. Supabase) instead of the shared-host approach.

## 6. Branch and start working

```
git checkout main && git pull
git checkout -b <NNN-feature>      # e.g. 002-ingestion, matching specs/<NNN-feature>/
claude
```

Claude Code automatically loads `CLAUDE.md`, `.claude/settings.json` and the `/speckit-*` skills
(`.claude/skills/`), so there's no per-person setup for that part. (Subagents are switched off for
now; they're kept in `.claude/agents-disabled/`.)

To build a feature, follow the step-by-step commands in **`docs/FEATURE_WORKFLOW.md`**
(spec → plan → tasks → build).

## Load the synthetic data (host, once)

Ingestion writes with its own database role, `rag_ingest`, whose password never goes in `.env`.

1. Apply the migrations with the ingest password set (creates `rag_ingest` on first run):
   ```
   $env:MIGRATION_DATABASE_URL = "postgresql://rag_owner:changeme@localhost:5432/rag_assistant"
   $env:RAG_APP_PASSWORD = "changeme"
   $env:RAG_INGEST_PASSWORD = "changeme"
   uv run alembic upgrade head
   ```
2. Create `.env.ingest` in the project root (git-ignored, read only by the sync, never by the API):
   ```
   INGEST_DATABASE_URL=postgresql://rag_ingest:changeme@localhost:5432/rag_assistant
   ```
3. Generate the synthetic users, groups and files (needs `MIGRATION_DATABASE_URL` from step 1,
   and `DATA_MODE=synthetic`, the default):
   ```
   uv run python scripts/gen_synthetic_data.py
   ```
   Creates 4 users (alice, bob, carol, dave `@example.com`, password `changeme`, or
   `SYNTHETIC_USER_PASSWORD`), groups HR and Sales, and in `data/raw/`: `hr/leave-policy.pdf`,
   `private/<name>.md`, `tables/leave_records.csv` and `_access.yaml` (who may see each file).
   The canary register goes to `data/processed/canaries.json`. Safe to re-run.
4. Load everything into the database:
   ```
   uv run python -m rag.ingestion sync
   ```
   Prints a JSON report (first run: 6 added). Re-run after changing files or `_access.yaml`;
   unchanged files are skipped, deleted files are removed.
5. Check in pgAdmin (as `rag_owner`): `documents`, `chunks` (with `allowed_users` /
   `allowed_groups`), `leave_records` and `table_catalog` are filled.

The first sync downloads the embedding model (about 130 MB) into `HF_HOME`; set `HF_HOME` to a
folder on D: (e.g. `D:\Yash Cubegle\Tools\huggingface`) to keep it off C:.

## Chat route and widget (spec 003)

1. Put provider keys in `.env` (never commit it): `GEMINI_API_KEY=...`, `GROQ_API_KEY=...`.
   Model ids per task are in `configs/models.yaml`; the API refuses to start if one is missing or `TBD`.
2. Optional: `WIDGET_ORIGIN=http://localhost:5173,http://localhost:5174` in `.env`: the browser origins
   allowed by CORS, comma-separated (`*` is refused). This is also the default.
3. Run migrations: `uv run alembic upgrade head` (adds the 0003 chat audit columns).
4. `docker compose up`, then open the Cubegle Assistant website at http://localhost (gateway; sign-in
   page, then the chat page), or the CubexHR HRMS at http://localhost:5174 (sign-in, then the
   employee's dashboard and profile with the chatbot in the corner, no second sign-in; spec 012).
   HR values on the HRMS pages other than name and email are sample content.
   Both share one look (spec 011): `frontend/*/src/tokens.css` and `brand.ts` must stay identical
   in the two folders. Both bundle the Inter font (`npm install` in each folder).
   The first question downloads the local prompt-injection classifier (about 700 MB) once.
5. Cache and reranker are on (`cache.enabled` / `reranker.enabled` in `configs/rag_config.yaml`;
   set either to `false` to switch it off). The first question downloads the reranker model once.

### Embedding the widget in a website

There are two frontends: `frontend/website` (a full-page chat site) and `frontend/widget` (a chat
button for other websites). The page at http://localhost:5174 is CubexHR, an HRMS that hosts the
widget the same way any site would. To put the widget on a real site:

1. `cd frontend/widget && npm run build` → one file, `frontend/widget/dist/widget.js`. Host it
   anywhere the site can load it.
2. Add to the site's pages, before `</body>`:
   ```html
   <script src="https://your-cdn/widget.js" data-build-crew-widget
           data-api-url="https://your-api-host" data-title="Cubegle Assistant"
           data-primary-color="#2457c5"></script>
   ```
   Only `data-api-url` matters; the title and color are optional.
3. Add the site's origin to `WIDGET_ORIGIN` in `.env` (comma-separated, e.g.
   `https://chat.example.com,https://intranet.example.com`) and restart the API; the API accepts
   browser requests from those origins only.
4. Optional, for a site that already signs its employees in (as CubexHR does): add
   `data-host-session` to the script tag and hand over the sign-in, so the chatbot shows no login:
   ```js
   window.BuildCrewWidget.setSession({ token, email, onSignedOut }); // after your sign-in
   window.BuildCrewWidget.clearSession();                           // on your log out
   ```
   In this mode the chat button shows only while a session is set; if the API rejects the token,
   the chatbot clears it and calls `onSignedOut`. Keep the token in memory, never in storage.

## SQL route (spec 004)

Data questions ("How many leave days did I take this year?") run generated SQL as `rag_reader`.

1. `uv run alembic upgrade head` applies `0004_sql_route` (revokes `EXECUTE` on dangerous
   functions such as `pg_sleep`, `pg_read_file`, `set_config` and every `lo_*` from `PUBLIC`,
   and gives `set_config` back to `rag_app` only), then `0005_rag_schema`.
2. Check it in psql as `rag_owner`:
   ```
   SET ROLE rag_reader; SELECT pg_sleep(0);        -- permission denied for function pg_sleep
   RESET ROLE; SET ROLE rag_app;
   SELECT set_config('app.user_id', 'x', true);   -- works
   ```
3. Fill in the `sql` task's model ids in `configs/models.yaml` (as for `intent` and `answer`).
   The limits (`max_rows`, `statement_timeout_seconds`, the denied-function list) are in the
   `sql:` block of `configs/rag_config.yaml`.

## Cloud document sources (spec 008)

Google Drive and OneDrive for Business are read-only sources, enabled per source in
`configs/sources.yaml` (`enabled: true`, plus the folder or drive id). Their keys go only in
`.env.ingest`, never in `sources.yaml` or the API environment. Names used by the code:

- Google Drive: `GDRIVE_SERVICE_ACCOUNT_FILE` (path to a read-only service account key).
- OneDrive for Business: `ONEDRIVE_TENANT_ID`, `ONEDRIVE_CLIENT_ID`, `ONEDRIVE_CLIENT_SECRET`
  (app-only, `Files.Read.All` and `Sites.Read.All`).

Run one source with `uv run python -m rag.ingestion sync --source gdrive`, or all enabled sources
with `uv run python -m rag.ingestion sync`. Users are matched by email and groups by exact name;
a file shared with anyone who is not in `rag.users` or `rag.groups` is skipped and listed in the
report. Scanned PDFs, images (`.png`, `.jpg`) and pictures inside PDFs need the `tesseract` binary (the
worker image installs it). Personal
OneDrive accounts are not supported yet.

## Known issues

- Running tests creates `rag_app` without a password (roles are cluster-wide). If the host DB is
  rebuilt after tests ran, set it again as `rag_owner`: `ALTER ROLE rag_app PASSWORD 'changeme'`.
- `changeme` passwords and Redis without a password are hackathon-only. Change them before any
  real data is used.

## 7. Staying in sync

Pull `main` periodically, especially right after a teammate's PR merges, so branches don't
drift far apart before integration.
