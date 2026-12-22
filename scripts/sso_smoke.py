"""SSO smoke test (spec 016): the same steps the sign-in window runs, without a browser. Dev only.

    uv run python scripts/sso_smoke.py [--base https://localhost] [--insecure]

For each synthetic user: Authorization Code + PKCE (S256) against the tenant's Keycloak realm,
the code traded for an ID token, the ID token traded at /api/auth/oidc/exchange for the app
token, then /auth/me and one question. Uses the synthetic realm password (`changeme`, from
keycloak/realms/*.json). Never prints a token.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import re
import secrets
import sys
import uuid
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

USERS = [
    ("cubegle", "alice@example.com", "What is our leave policy?", "20"),
    ("acme", "erin@acme.example", "What is our leave policy?", "18"),
]
PASSWORD = "changeme"  # synthetic realm users only


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign_in(base: str, verify: bool, tenant: str, email: str) -> tuple[str | None, str]:
    api = f"{base}/api"
    redirect_uri = f"{base}/sso/login.html"
    with httpx.Client(verify=verify, timeout=30, follow_redirects=False) as http:
        cfg = http.get(f"{api}/auth/sso/config", params={"tenant": tenant}).json()
        verifier, state, nonce = _b64(secrets.token_bytes(48)), _b64(secrets.token_bytes(16)), _b64(
            secrets.token_bytes(16)
        )
        challenge = _b64(hashlib.sha256(verifier.encode()).digest())
        query = urlencode(
            {
                "response_type": "code",
                "client_id": cfg["client_id"],
                "redirect_uri": redirect_uri,
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        page = http.get(f"{cfg['authorization_endpoint']}?{query}", follow_redirects=True)
        found = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text)
        if not found:
            return None, f"no login form (HTTP {page.status_code})"
        action = html.unescape(found.group(1))
        login = http.post(action, data={"username": email, "password": PASSWORD})
        location = login.headers.get("location", "")
        params = parse_qs(urlparse(location).query)
        if params.get("state") != [state] or "code" not in params:
            return None, f"login did not redirect back with a code (HTTP {login.status_code})"
        tokens = http.post(
            cfg["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": params["code"][0],
                "redirect_uri": redirect_uri,
                "client_id": cfg["client_id"],
                "code_verifier": verifier,
            },
        )
        if tokens.status_code != 200:
            return None, f"token endpoint HTTP {tokens.status_code}"
        exchanged = http.post(
            f"{api}/auth/oidc/exchange",
            json={"id_token": tokens.json()["id_token"], "tenant": tenant, "nonce": nonce},
        )
        if exchanged.status_code != 200:
            return None, f"exchange HTTP {exchanged.status_code}"
        return exchanged.json()["access_token"], "ok"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://localhost")
    parser.add_argument("--insecure", action="store_true", help="accept a self-signed cert")
    args = parser.parse_args(argv)
    base, verify = args.base.rstrip("/"), not args.insecure
    failures = 0
    for tenant, email, question, expect in USERS:
        token, why = sign_in(base, verify, tenant, email)
        if token is None:
            print(f"FAIL {tenant}/{email}: {why}")
            failures += 1
            continue
        with httpx.Client(verify=verify, timeout=180) as http:
            auth = {"Authorization": f"Bearer {token}"}
            me = http.get(f"{base}/api/auth/me", headers=auth).json()
            reply = http.post(
                f"{base}/api/chat",
                json={"question": question, "session_id": str(uuid.uuid4())},
                headers=auth,
            ).json()
        ok = me.get("email") == email and expect in reply.get("answer", "")
        failures += not ok
        short = reply.get("answer", "").replace("\n", " ")[:100]
        print(f"{'ok ' if ok else 'FAIL'} {tenant}/{email}: signed in via SSO | {short}")
    print("all SSO checks passed" if not failures else f"{failures} SSO check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
