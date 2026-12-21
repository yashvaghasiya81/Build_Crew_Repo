# Event-driven ingestion (future: production scaling)

> Status: **idea / not started**. Spec 008 (`specs/008-cloud-connectors/`) added Google Drive and OneDrive polling sync first; this push-based design is still the later plan. When we build it, run `/speckit-specify` with this file as
> input to create `specs/007-event-ingestion/`. Today the sync (spec 002) runs by hand:
> `uv run python -m rag.ingestion sync`.

## Goal
When a client adds, updates or deletes a file in their storage, the chatbot's index updates
automatically (parse → chunk → embed → pgvector, ACL updated, `acl_version` bumped), within
seconds, for any number of files and clients.

## Architecture

```
Client storage (S3 / Azure Blob / GCS / SharePoint / Google Drive)
      │  ① storage event: "file X created / updated / deleted / permissions changed"
      ▼
Webhook receiver or event bus ──► ② Queue (arq on Redis → later SQS / Pub/Sub)
                                        │  one message per file
                                        ▼
                         ③ Ingestion workers (N copies, autoscaled)
                            download → parse → chunk → embed → write
                                        │
                                        ▼
                         ④ Postgres + pgvector (documents, chunks, ACL, acl_version bump)

   ⑤ Reconciliation job (every few hours / nightly): list storage, compare hashes,
      queue anything the events missed
```

## Building blocks

| Part | What it does | Notes |
|---|---|---|
| ① Storage events | Storage pushes a change event; no polling | S3 Event Notifications, Azure Event Grid, GCS Pub/Sub notifications, SharePoint/Graph webhooks + delta query, Google Drive push notifications + changes API |
| ② Queue | Absorbs spikes, retries, dead-letter queue for files that keep failing | Start with **arq** (already in `pyproject.toml` and the `worker` compose service) |
| ③ Workers | One job = one document; many run in parallel | Scale on queue length (e.g. KEDA on Kubernetes); GPU workers only if embedding volume is high |
| Idempotency | Skip if `content_hash` / source version already ingested; ignore stale versions | Already in spec 002 (`content_hash` skip) |
| ④ Per-document transaction | Replace old chunks with new in one transaction; bump `acl_version` | Already in spec 002 (`sql_store.py`) |
| ⑤ Reconciliation | Fixes lost events (webhook down, subscription expired) | Never rely on events alone |
| Source permissions | In production the ACL comes from the storage's sharing, not `_access.yaml`; permission-only events update ACL without re-embedding | Already split in spec 002 (`update_acl`) |
| Multi-tenant | `tenant_id` (or schema/DB per client), separate queue partition and credentials | Not built |
| Monitoring | Queue length, failures, dead-letter count, lag "file changed → searchable" | Alerts on thresholds |

## What changes in our code

| Today | Production |
|---|---|
| `run_sync()` scans the whole folder under one global lock | Split into `ingest_document(source_id)` jobs, locked per document; parse/chunk/embed/ACL code reused |
| `local_connector.py` only | Add `s3_connector.py`, `sharepoint_connector.py`, `gdrive_connector.py` behind the same connector interface |
| Sync started by hand | Webhook receiver → queue → workers, plus a scheduled reconciliation job |
| `rag_ingest` role, `.env.ingest` | Keep: workers use only this role, never the API's; secrets move to a secret manager |

## Rollout

1. **Demo**: folder watcher (`watchfiles`) or a scheduled arq sync on the local folder.
2. **First client**: storage events → arq queue → per-document workers + nightly reconciliation.
3. **Many clients / large volume**: managed queue (SQS / Pub/Sub), autoscaled workers, tenant
   isolation, monitoring and alerts.

## Cost: what is free

Checked 2026-12; cloud free tiers change, so re-check before choosing.

| Item | Free? |
|---|---|
| arq, Redis, RabbitMQ, Celery | ✅ Free open source (self-hosted) |
| Postgres + pgvector | ✅ Free open source; ❌ managed Postgres (RDS, Cloud SQL, Azure) is paid |
| Embedding model (`bge-small`) and reranker on CPU | ✅ Free (local); ❌ GPU servers are paid |
| `watchfiles` folder watcher | ✅ Free |
| S3 Event Notifications | ✅ No charge for the notification itself (S3 storage is paid) |
| AWS SQS | ✅ 1M requests/month free, then paid |
| Azure Event Grid | ✅ 100k operations/month free, then paid |
| GCP Pub/Sub | ✅ 10 GiB/month free, then paid |
| SharePoint / Graph webhooks, Google Drive changes API | ✅ No extra cost (part of the client's M365 / Workspace plan; API quotas apply) |
| Kubernetes + KEDA autoscaling | ✅ Software free; ❌ the cluster/servers are paid |
| Prometheus + Grafana | ✅ Free open source (Grafana Cloud has a free tier) |
| HashiCorp Vault / Infisical (secrets) | ✅ Free open-source editions; cloud secret managers are low-cost paid |
| Servers that run the workers, API, DB | ❌ Always paid in the cloud (free only on your own machine) |

**Summary:** stage 2 can be built with only free software, plus the server it runs on.
Stage 3 is free to start (cloud free tiers), but costs money as volume grows: mainly managed
queue/DB, servers and GPUs.
