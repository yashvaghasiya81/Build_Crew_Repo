# Deploying Build_Crew for a customer (spec 018)

This is the checklist for moving from the LAN demo (`https://192.168.1.11`, self-signed) to a real server with a
domain. Everything still runs with `docker compose`; only settings change.

## 1. Server and domain

- A Linux VM with Docker (4 vCPU, 8 GB RAM is enough for the demo load), ports 80 and 443 open, nothing else.
- A DNS `A` record, e.g. `chat.example.com` → the server's IP.
- Copy the repository and create `.env` (from `.env.example`) with **new** secrets: `JWT_SECRET`, `POSTGRES_PASSWORD`,
  `RAG_APP_PASSWORD`, `RAG_READER_PASSWORD`, `RAG_INGEST_PASSWORD`, `KEYCLOAK_ADMIN_PASSWORD`,
  `KEYCLOAK_DB_PASSWORD`. Set `PUBLIC_URL=https://chat.example.com` and `AUTH_PASSWORD_LOGIN=false`.
- `DATA_MODE` stays `synthetic` until paid, contracted models are configured (`configs/models.yaml`).

## 2. HTTPS with Let's Encrypt (free)

1. Start once with the self-signed certificate (`scripts/make_dev_cert.sh`), so nginx can start.
2. In `nginx/nginx.conf`, uncomment the `/.well-known/acme-challenge/` location in the port-80 server.
3. Add a certbot service to `docker-compose.yml`:

   ```yaml
   certbot:
     image: certbot/certbot
     volumes:
       - ./letsencrypt:/etc/letsencrypt
       - ./certbot-www:/var/www/certbot
   ```

   and mount `./certbot-www:/var/www/certbot:ro` and `./letsencrypt:/etc/letsencrypt:ro` in the gateway.
4. `docker compose run --rm certbot certonly --webroot -w /var/www/certbot -d chat.example.com --email you@example.com --agree-tos --no-eff-email`
5. Switch the two `ssl_certificate` lines in the 443 server to `/etc/letsencrypt/live/chat.example.com/...`
   (commented there) and `docker compose exec gateway nginx -s reload`.
6. Renewal: a daily host cron `docker compose run --rm certbot renew && docker compose exec gateway nginx -s reload`.

## 3. Sign-in (Keycloak)

- Keycloak runs at `https://chat.example.com/kc/` (`KC_HOSTNAME` follows `PUBLIC_URL`). For production, switch its
  command from `start-dev` to `start --optimized` after a build, or keep `start-dev` behind the gateway for a pilot.
- In each realm (`/kc/admin/`), set the client `build-crew` redirect URI to `https://chat.example.com/sso/login.html`,
  remove the demo users, and connect the customer's directory (LDAP / Azure AD / Google) under *Identity providers*.
- A customer with their own OIDC provider: set `tenants.oidc_issuer` for that tenant (spec 016).

## 4. A new customer (tenant)

1. Insert the tenant (`slug`, `name`) and its first admin user (role `admin`) as `rag_owner`.
2. Create the Keycloak realm (copy `keycloak/realms/acme.json`, change names and users).
3. The admin signs in, opens **Admin**, adds people and groups, uploads documents, sets allowed websites and copies
   the embed snippet (spec 017, 018).

## 5. Backups and restore

- The `backup` service dumps the database every night at 02:00 UTC into `./backups` and keeps 7 days.
  Copy `./backups` off the server (e.g. `rclone` to object storage) daily.
- Test a restore monthly: `.\scripts\restore.ps1 -Dump backups\<file> -Database restore_check` and compare counts.
- Disaster restore: stop `api`, `telegram`, the worker; `restore.ps1 -Dump <file> -Database rag_assistant -Replace`.

## 6. Monitoring

- `docker compose ps` shows every service's health. Uptime Kuma (`http://127.0.0.1:3001`, reach it with an SSH
  tunnel) monitors `https://chat.example.com/api/healthz/deep`, `/kc/realms/<tenant>` and the website, and alerts
  by email or chat.

## 7. Before going live

- Legal: review the drafts in `docs/legal/` with a lawyer and fill in company details.
- Close ports 5432 and 6379 (publish them to `127.0.0.1` only or not at all) and change the pgAdmin password.
- Run `uv run pytest tests/security` and the smoke scripts (`scripts/gw_smoke.py`, `scripts/admin_smoke.py`).
