# Task 2: Access and Auth (what was built, in plain words)

Branch: `feature/access-auth` · Date: 17 Dec 2026

## The big idea in 30 seconds

1. A user logs in with email + password and gets back a **token** (a signed string).
2. On every later request, the user sends that token. The server checks it and works out
   **who** the user is.
3. The token says **only who you are** (your user id). It never says which groups you are in.
   The server looks up your groups **fresh from the database on every request**.
   So if an admin removes you from the "HR" group, it takes effect on your very next request,
   not when your token expires.
4. Tokens die after **15 minutes**. Logging out kills your token straight away.

## What each new file does

### `src/rag/access/` (login and "who is this user?")

| File | In plain words |
|---|---|
| `base.py` | The "contracts" (Protocols). It says *what* an auth provider, a user/group store and a revocation list must be able to do, without saying *how*. Also holds the simple data shapes: `User`, `UserRecord`, `IssuedToken`, `VerifiedToken`, and the one error type `AuthError`. |
| `passwords.py` | Turns a password into a safe hash (scrypt, built into Python, so no new library) and checks a password against a hash. A broken or unknown hash simply never matches; it never crashes. |
| `local_jwt.py` | Makes and checks tokens (JWTs). A token holds only 4 things: `sub` (user id), `jti` (a unique token id), `iat` (issued at) and `exp` (expires at). It only accepts tokens signed with our secret using HS256. Tricks like `alg: none` are rejected. Logging out puts the token's `jti` on a "revoked" list. |
| `memory_store.py` | Fake, in-memory versions of the user/group store and of the revoked-token list. Used by tests, so tests need no Postgres or Redis. |
| `redis_revocation.py` | The real revoked-token list, kept in Redis. Each entry deletes itself when the token would have expired anyway. **If Redis is down, every token is treated as revoked** (safe default: "fail closed"). |
| `sql_store.py` | The real user/group store. It reads the `users`, `groups` and `user_groups` tables that Yash's migration made. It runs a fresh query every time (no caching), so group changes show up immediately. |
| `service.py` | The one entry point: `login(email, password)`, `logout(token)` and `current_user(token) -> User`. `current_user` takes the id from the token, then loads the user and their groups from the store. |
| `__init__.py` | The public list of what other modules may import from `access/`. |

### `src/rag/api/main.py` (the web server)

| Endpoint | What it does |
|---|---|
| `GET /healthz` | Returns `{"status": "ok"}`. No login needed. Lets Docker check the app is alive. |
| `POST /auth/login` | Body `{"email": ..., "password": ...}`. Returns `{"access_token", "token_type": "bearer", "expires_in": 900}`. |
| `POST /auth/logout` | Send `Authorization: Bearer <token>`. Revokes that token. Returns 204. |
| `GET /auth/me` | Returns your id, email and current groups. Handy for testing. |

There is also a `current_user` **dependency**. Any future endpoint (for example `/chat`) just
adds `user: CurrentUser` to its arguments and gets the logged-in user, or a 401 automatically.

When the app starts for real (Docker / uvicorn), it:
1. checks the data policy (refuses to start if `DATA_MODE=real` with a `synthetic_only` model),
2. connects to Postgres (for users/groups) and Redis (for revoked tokens).

Tests skip step 2 by passing in the in-memory stores.

## Security rules this code follows

- **Identity only from `sub`.** Extra claims such as `groups`, `roles` or `group_ids` inside a
  token are ignored completely.
- **Groups from the database every request**, never from the token.
- **Every 401 looks the same** (`{"detail": "Not authenticated"}`). An attacker can't tell
  whether a token was expired, revoked, badly signed or for a deleted user.
- **Login gives no hints.** A wrong password and an unknown email return the same 401, and take
  about the same time (we hash a dummy password when the email doesn't exist).
- **Deleted user = 401** on their next request, even with an unexpired token.
- **Redis down = reject**, never "let everyone in".

## Tests added

| File | What it proves |
|---|---|
| `tests/security/test_auth_security.py` | Missing, malformed, expired, revoked, wrongly signed, `alg: none`, missing-claim and unknown-user tokens all get 401. All 401s are identical. Fake group claims are ignored. A group removed (or added) in the store takes effect on the next request. Logout kills only that one token. Wrong password and unknown email look identical. |
| `tests/unit/access/test_access_unit.py` | Password hashing, token expiry after 15 min, unique `jti`, revocation, groups reloaded each call, `acl_version` passed through, Redis store sets a TTL and fails closed. |
| `tests/unit/api/test_api_basics.py` | `/healthz`, login response shape, bad request body gives 422, logout without a token gives 401. |
| `tests/integration/test_sql_user_store.py` | The SQL store against the real migrated tables. **Skipped locally** unless `TEST_ADMIN_DATABASE_URL` is set; CI sets it, so it runs there. |

## Results (run on 17 Dec 2026)

```
uv run ruff check .        -> All checks passed!
uv run mypy src            -> Success: no issues found in 27 source files
uv run pytest              -> 72 passed, 24 skipped
uv run pytest tests/security -> 32 passed, 19 skipped
```

The skipped tests all need a test database (`TEST_ADMIN_DATABASE_URL`). That includes Yash's
row-level security tests and the new SQL store test. They run in CI.

## How to try it yourself

```
uv run pytest tests/security/test_auth_security.py -v
```

To run the API locally (needs `.env` pointing at Yash's Postgres and Redis):

```
uv run uvicorn rag.api.main:app --reload
```

Then open http://localhost:8000/docs to try login, `/auth/me` and logout in the browser.
To log in you need a user row whose `password_hash` was made with `hash_password()`:

```
uv run python -c "from rag.access import hash_password; print(hash_password('your-password'))"
```

## Things to know / not done yet

- **No files outside `src/rag/access/`, `src/rag/api/`, `tests/` and this doc were changed**, so
  nothing in Yash's folders was touched.
- **The table contract was not changed.** One addition to the store Protocol:
  `get_user_by_email(email)`, which login needs. It only reads the existing `email` column.
- **Docker needs a few fixes from Yash** before the api container runs. See the next section.
- **No login rate limit yet.** The plan puts per-user rate limits in Redis in a later phase;
  until then, someone could try many passwords quickly.
- **No sign-up / user creation endpoint.** Users come from seed data (Phase 2 synthetic data
  script).

## What Yash needs to do

Yash owns Docker, `shared/`, the migrations and CI (`.github/CODEOWNERS` makes Yash the
reviewer of every file). None of this blocks merging Task 2: all its tests pass with the
in-memory stores. But the **api container will not start** until items 1 and 2 are done.

### Must do (so `docker compose up` works)

1. **Fix the api start command.** In both `Dockerfile` (`CMD`) and `docker-compose.yml`
   (`api` → `command`), change `src.rag.api.main:app` to `rag.api.main:app`.
   Our code imports itself as `rag.…`, not `src.rag.…`.

2. **Fix the Dockerfile install order.** Right now it copies only `pyproject.toml`, runs
   `uv sync --no-dev || true`, and copies `src` afterwards. Without `src/rag` the project install
   can fail, and `|| true` hides the error. Suggested version:
   ```dockerfile
   FROM python:3.12-slim
   WORKDIR /app
   RUN pip install --no-cache-dir uv
   COPY pyproject.toml uv.lock ./
   RUN uv sync --no-dev --frozen --no-install-project
   COPY src ./src
   COPY configs ./configs
   RUN uv sync --no-dev --frozen
   CMD ["uv", "run", "uvicorn", "rag.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
   ```
   Keep the install **editable** (uv's default). Settings find `configs/models.yaml` by going
   up from `src/rag/shared/settings.py`, so the code has to stay in `/app/src`.

3. **The `worker` service points at a file that does not exist yet**
   (`src.rag.shared.worker.WorkerSettings`), so that container will crash on start. Either add
   `shared/worker.py` or leave `worker` out until Phase 2 (`docker compose up api`).

4. **The `web` service has no `web/Dockerfile` yet**, so `docker compose up` (and the
   teammate command `docker compose up --no-deps api worker web`) fails at the build step. Until
   the widget exists, start only the api: `docker compose up --no-deps api`.

### Must check in `.env.example`

5. **`JWT_SECRET` must be at least 32 characters**, or the app refuses to start. Make sure
   `.env.example` has a `JWT_SECRET=` line with a note saying so, and how to make one:
   ```
   uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
   Each person can use their own secret. Tokens only need to be checked by the same api that
   issued them.
6. Optional: `JWT_TTL_MINUTES` (default 15, max 60) already exists in `settings.py` and can
   be listed there too.

### Database: nothing to change

7. **No new migration is needed.** Task 2 only reads `users`, `groups` and `user_groups`, and
   migration 0001 already gives `rag_app` SELECT on all three. The table contract is unchanged.
8. **Phase 2 seed script:** every user's `password_hash` must be made with
   `rag.access.hash_password(...)` (scrypt format). Any other format, such as the `'x'` used
   in test fixtures, can never log in. That's on purpose: a broken hash fails safely.

### Recommended (security of the shared host)

9. **Put a password on Redis.** Revoked tokens live in Redis. Right now Redis on Yash's machine
   has no password and is open on the WiFi on port 6379. Anyone on the same network could
   delete a revocation entry and use a logged-out token again. Add `requirepass` (for example
   `command: redis-server --requirepass ${REDIS_PASSWORD}` in compose) and use
   `REDIS_URL=redis://:<password>@<host>:6379/0`.
10. **Postgres** `rag_app` uses the password `changeme` on the shared host. Fine for synthetic
    data, but change it before any real data.

### CI: nothing to change

11. CI already sets `TEST_ADMIN_DATABASE_URL`, so the new SQL store test
    (`tests/integration/test_sql_user_store.py`) will run there automatically.
