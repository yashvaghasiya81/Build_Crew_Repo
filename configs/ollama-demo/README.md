# Ollama demo (optional, demo only)

Runs the intent and answer tasks on an Ollama container instead of Gemini + Groq, with Gemini as
the fallback. SQL (leave data) stays on Gemini + Groq: small models write wrong queries. Nothing in this folder is used unless you choose it as below.
No app code, `docker-compose.yml`, `.env` or `configs/models.yaml` change.

| File | What it does |
|---|---|
| `models.yaml` | Maps intent/answer to `ollama_chat/qwen2.5:3b`, falling back to `gemini/gemini-2.5-flash`, and sql to Gemini + Groq; all `data_class: synthetic_only` |
| `compose.yaml` | One PC: adds an `ollama` service (port 11434 on this PC only) and points the `api` service at it |
| `ollama-server.yaml` | Two PCs: runs only Ollama, reachable from the Wi-Fi, for an app stack on another PC |

## One PC: everything here

```sh
docker compose -f docker-compose.yml -f configs/ollama-demo/compose.yaml up -d
# first time only (models are kept in the ollama_models volume):
docker compose -f docker-compose.yml -f configs/ollama-demo/compose.yaml exec ollama ollama pull qwen2.5:3b
# before the demo: load the model (the first call takes 15-35 s; the intent step waits only 20 s)
docker compose -f docker-compose.yml -f configs/ollama-demo/compose.yaml exec ollama ollama run qwen2.5:3b hi
```

Ask a question, then `docker compose logs api --since 10m | Select-String "ollama_chat|gemini"`:
`ollama_chat/qwen2.5:3b` means Ollama answered, `gemini/...` means the fallback did.

Demo off (plain `docker compose up` is always the normal Gemini + Groq stack):

```sh
docker compose -f docker-compose.yml -f configs/ollama-demo/compose.yaml stop ollama
docker compose up -d --force-recreate api
```

## Two PCs: Ollama on one, the app on another (same Wi-Fi)

**Ollama PC**

1. Get the app PC's Wi-Fi IPv4 (`ipconfig` on it), e.g. `192.168.1.50`.
2. In PowerShell **as Administrator**, block port 11434 for every address except the app PC.
   Docker Desktop's own firewall rule otherwise lets the whole Wi-Fi in, and Ollama has no password.
   ```powershell
   # replace 192.168.1.50 with the app PC's IP: the IPv4 ranges are "everything except it", plus all IPv6
   New-NetFirewallRule -DisplayName "Ollama demo: only 192.168.1.50" -Direction Inbound -Protocol TCP -LocalPort 11434 -Action Block -RemoteAddress "0.0.0.0-192.168.1.49","192.168.1.51-255.255.255.255","::-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff"
   ```
3. If `compose.yaml` from here is running, stop its Ollama: `docker stop build_crew_repo-ollama-1`.
   Then start Ollama alone (same models volume) and load the model:
   ```sh
   docker compose -f configs/ollama-demo/ollama-server.yaml up -d
   docker compose -f configs/ollama-demo/ollama-server.yaml exec ollama ollama run qwen2.5:3b hi
   ```
4. Give the app PC this PC's Wi-Fi IPv4 (`ipconfig`).

**App PC** (plain `docker compose`, not `compose.yaml` from here: that would add its own Ollama)

1. Get this folder (`git pull`). Only `models.yaml` is used there.
2. Test: `curl.exe http://<ollama-pc-ip>:11434/api/tags` lists `qwen2.5:3b`.
3. Add to `.env` (keep `GEMINI_API_KEY` and `GROQ_API_KEY`, used for SQL and as the fallback):
   ```
   MODELS_CONFIG=configs/ollama-demo/models.yaml
   OLLAMA_API_BASE=http://<ollama-pc-ip>:11434
   ```
4. `docker compose up -d --force-recreate api telegram`, ask a question, and check the API log
   as above.

**Afterwards:** on the app PC, remove the 2 `.env` lines and recreate `api` and `telegram`. On the
Ollama PC, run `docker compose -f configs/ollama-demo/ollama-server.yaml down` and, as Administrator,
`Remove-NetFirewallRule -DisplayName "Ollama demo*"`.

The router gives out IPs by DHCP, so they can change after a restart: check both before each demo
(or reserve them in the router). If the app PC's IP changes, the firewall rule blocks it.

## Notes

- Keep `DATA_MODE=synthetic`: the Ollama PC sees questions and document text. The startup check
  refuses `DATA_MODE=real` with this file.
- Speed measured on a PC with 8 CPUs and no GPU, answer with about 1,400 words of document text:
  `qwen2.5:3b` 34-37 s (fits the 40 s answer timeout), `qwen2.5:7b` 78 s (does not).
  To use 7b, change the model in `models.yaml` and raise `models.timeout_seconds.answer` in
  `configs/rag_config.yaml`. A whole question must still finish within the gateway's 120 s.
- If the Ollama PC can't be reached, the app notices within 2 seconds, uses Gemini, and tries Ollama
  again after 30 seconds. A call that times out is cancelled, so Ollama stops working on it.
- Gemini's free tier allows 500 requests a day. Once they are used up there is no other fallback here.
- If Ollama is down, times out or sends a bad reply, that call goes to Gemini. If an answer came
  from Gemini, the demo wasn't fully on Ollama.
- `OLLAMA_CONTEXT_LENGTH` is 8192, because the 4096 default could silently cut off retrieved text.
