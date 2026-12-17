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
| `api` | built from repo `Dockerfile` (`python:3.12-slim` + `uv sync`) | FastAPI app, `uvicorn --reload`. Bind-mounts `./src` and `./configs` so local edits apply live. | 8000 |
| `worker` | same image as `api` | Background task queue (`arq`) — handles ingestion sync jobs. | — |
| `web` | `web/Dockerfile` (not built yet — comes with the React+Vite implementation) | Chat widget UI. | 5173 |

`api`/`worker` depend on `postgres`/`redis` in `docker-compose.yml`, so a plain `docker compose up`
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
- Seed synthetic data once (Phase 2), against this DB.

The host can also run their own `api`/`worker`/`web` locally with a plain `docker compose up`
(it reuses the same `postgres`/`redis` containers for its own dev work).

## 5. Everyone else's machine

Edit `.env`:
```
DATABASE_URL=postgresql://rag_app:changeme@<host-LAN-IP>:5432/rag_assistant
REDIS_URL=redis://<host-LAN-IP>:6379/0
```

Then:
```
docker compose up --no-deps api worker web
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
git checkout -b feature/<your-module>
claude
```

Claude Code automatically loads `CLAUDE.md` and `.claude/settings.json` — no per-person setup
needed for that part.

## 7. Staying in sync

Pull `main` periodically, especially right after a teammate's PR merges, so branches don't
drift far apart before integration.
