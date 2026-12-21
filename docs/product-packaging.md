# Product packaging: self-hosted install for clients (future)

> Status: **idea / not started**. Notes for later, nothing here is built. When we start, turn
> each part into a spec with `/speckit-specify`. Related: `docs/event-ingestion.md` (automatic
> ingestion and scaling).

## Goal
A client downloads our software, gives it their **sources**, **Postgres**, **Redis** and **AI
model API keys**, and the product sets itself up and is ready to run. Each client runs their own
install on their own servers; their data never leaves them.

## 1. Connectors: one place for every supported source

### What exists today
- `configs/sources.yaml`: `local` (enabled, `root: data/raw`, `manifest: _access.yaml`);
  `gdrive` and `s3` are placeholders with no code.
- `src/rag/ingestion/base.py`: the `Connector` interface (`list_files()`, `read_bytes()`,
  `read_manifest()`).
- `src/rag/ingestion/local_connector.py`: the only real connector (PDF, text/markdown, CSV).
- `rag.documents` has `source` + `source_id` (unique together); every row is `source = 'local'`.
- Missing: a registry, use of the `enabled:` flags, a loop over connectors. `run_sync()` in
  `ingestion/service.py` hard-codes `LocalConnector`.

### Plan
```
src/rag/ingestion/connectors/
├── __init__.py      ← REGISTRY: every available connector
├── local.py         ← moved from local_connector.py (no logic change)
├── s3.py            ← later
├── sharepoint.py    ← later
└── gdrive.py        ← later
```

```python
REGISTRY = {
    "local": LocalConnector,
    # "s3": S3Connector,
    # "gdrive": GDriveConnector,
}

def build_connector(name: str, cfg: dict) -> Connector:
    cls = REGISTRY.get(cfg.get("type", name))
    if cls is None:
        raise ValueError(f"unknown connector type for source {name!r}")
    return cls.from_config(cfg)
```

```yaml
# configs/sources.yaml
connectors:
  local:                 # source name -> documents.source
    type: local          # class from the registry
    enabled: true
    root: data/raw
    manifest: _access.yaml
  client_s3:
    type: s3
    enabled: false
    bucket: acme-docs
```

- `run_sync()` loops over enabled connectors; `sync()` takes `source=name`, so a source only
  adds, updates or deletes **its own** documents. The global lock stays.
- No credentials in `sources.yaml`; they go in `.env.ingest` (later: encrypted in the DB).
- Adding a source = 1 connector file + 1 registry line + 1 `sources.yaml` entry.
- Every connector must give the pipeline: a stable id (`source` + `source_id`), the content,
  who may see it (users/groups), and a version (hash/ETag/modified time).
- Later: more parsers (DOCX, PPTX, XLSX, HTML, OCR via `docling`/`unstructured`/`tesseract`);
  non-file sources (Confluence, Notion, Zendesk) become text documents; database sources go to
  the SQL route, not embeddings; map source permissions to our users/groups; change tracking
  per source (see `docs/event-ingestion.md`).

## 2. Multiple clients: which model

| Option | How | Good | Bad |
|---|---|---|---|
| **A. One install per client** (chosen) | Own DB, Redis, API, config; same code | Strongest isolation, almost no code change | More installs to run and update |
| B. One DB per client, shared app | App picks the client's DB by login | Good isolation, one app | Per-client connections and config |
| C. Shared tables + `tenant_id` | RLS on tenant + user | Cheapest at 100+ clients | Biggest change; a bug could leak across clients |

The self-hosted product is **Option A**. Today's code already serves one company per install.

## 3. What we ship

| Piece | What it is |
|---|---|
| Docker images (`api`, `worker`, `web`) | Pre-built, versioned (`v1.0`, `v1.1`); no Python install for the client |
| `docker-compose.yml` (later a Helm chart) | One command to start; Kubernetes for big clients |
| Optional bundled Postgres (pgvector) + Redis | For clients without their own: "bring your own" or "use ours" |
| Setup wizard (web, first run) | Asks for DB, Redis, keys, sources; tests each before saving |
| Connector registry | The wizard shows only connectors the product supports |
| Admin panel | Manage sources, users/groups, models; "Sync now"; status |

## 4. Setup wizard steps

```
docker compose up → open http://<server>:<port>/setup
  ① Database   ② Redis   ③ AI models   ④ Sources   ⑤ Admin + users
→ "Setup complete" → first sync → chatbot ready
```

| Step | Checks |
|---|---|
| Postgres | Connects; version ≥ 16; `pgvector` available; may create roles/schemas. Then runs migrations (schema `rag`, roles `rag_app`/`rag_reader`/`rag_ingest`, RLS) |
| Redis | Connects and can write |
| AI models | One tiny test call per key; shows which model serves intent, answer, SQL |
| Sources | Each connector can list files with read permission |
| Users | Create the admin; add users/groups or connect SSO (Azure AD / Google / Okta) |

## 5. Config and secrets

- Settings (sources, models, options) in `rag.settings` / `rag.connectors` tables in the
  client's own Postgres, editable in the admin panel. YAML files stay only as defaults.
- Secrets (API keys, source credentials, DB passwords) **encrypted** with a master key created
  at install, kept in a file/env var the client controls. Never plain text in the DB.
- The API still never holds `rag_ingest` or `rag_owner` credentials (same role split as today).

## 6. Changes from today's code

| Today | Product |
|---|---|
| `.env`, `.env.ingest`, YAML edited by hand | Wizard + admin panel, saved encrypted in the DB |
| `sources.yaml` + local folder only | Connector registry + S3/SharePoint/Drive connectors |
| Users from the synthetic generator | Admin-created users or SSO (`ExternalJWTProvider`, on the roadmap) |
| `DATA_MODE=synthetic`, free models | Real client data: paid/enterprise keys (no training on data) or local models (Ollama). The data-policy check already blocks free-tier models with real data |
| Migrations run by hand | Run automatically on first start and on every upgrade |
| Manual sync | Scheduled sync + "Sync now" (later: storage events) |

## 7. Decide early

1. **Bring-your-own Postgres limits**: managed DBs (AWS RDS, Azure) must allow `pgvector` and
   role creation; the wizard explains clearly when they don't.
2. **Upgrades**: new image version → automatic migrations; never break existing data.
3. **Licensing**: a license key checked at start, working offline, if we sell it.
4. **No phone-home by default**: no telemetry unless the client turns it on.

## 8. Build order (when we start)

1. Connector registry (section 1).
2. Config and secrets in the DB (encrypted) + admin API.
3. Setup wizard (web) + automatic migrations.
4. Docker images + compose with bundled or bring-your-own DB and Redis.
5. SSO, more connectors, Helm chart.
