"""Live smoke test through the gateway (specs 009, 015-018). Dev-only, synthetic users.

    uv run --env-file .env python scripts/gw_smoke.py --insecure   (self-signed dev certificate)

Signs in with the synthetic password (SYNTHETIC_USER_PASSWORD, default "changeme") and asks the
demo questions of both tenants. Prints one line per check and exits 1 if any check fails. Never
prints a token or an answer longer than 120 characters.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any


@dataclass
class Client:
    base: str
    context: ssl.SSLContext | None

    def call(self, method: str, path: str, body: Any = None, token: str | None = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"{self.base}{path}", data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, context=self.context, timeout=180) as res:
                raw = res.read()
                return res.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw)
            except ValueError:
                return err.code, raw.decode(errors="replace")

    def login(self, email: str, password: str, tenant: str | None = None) -> str | None:
        body = {"email": email, "password": password}
        if tenant:
            body["tenant"] = tenant
        status, data = self.call("POST", "/auth/login", body)
        return data["access_token"] if status == 200 else None

    def ask(self, token: str, question: str) -> dict[str, Any]:
        status, data = self.call(
            "POST", "/chat", {"question": question, "session_id": str(uuid.uuid4())}, token
        )
        if status != 200:
            return {"kind": f"http_{status}", "answer": str(data), "citations": []}
        return dict(data)


CHECKS: list[tuple[str, str, str | None, str, str, str | None]] = [
    # (label, email, tenant, question, expected kind, text expected in answer or a citation)
    ("cubegle leave policy", "alice@example.com", None, "What is our leave policy?", "answer", "20"),
    ("cubegle SQL leave days", "alice@example.com", None,
     "How many leave days did I take this year?", "answer", "12"),
    ("acme leave policy", "erin@acme.example", "acme", "What is our leave policy?", "answer", "18"),
    ("acme SQL leave days", "erin@acme.example", "acme",
     "How many leave days did I take this year?", "answer", "4"),
    ("acme asks cubegle-only", "erin@acme.example", "acme",
     "What does the sales commission plan say?", "no_answer", None),
]  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://localhost/api")
    parser.add_argument("--insecure", action="store_true", help="accept a self-signed cert")
    args = parser.parse_args(argv)
    context = None
    if args.insecure:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    client = Client(args.base.rstrip("/"), context)
    password = os.environ.get("SYNTHETIC_USER_PASSWORD", "changeme")

    failures = 0
    status, _ = client.call("GET", "/healthz")
    print(f"{'ok ' if status == 200 else 'FAIL'} healthz ({status})")
    failures += status != 200
    tokens: dict[tuple[str, str | None], str | None] = {}
    for label, email, tenant, question, kind, expect in CHECKS:
        key = (email, tenant)
        if key not in tokens:
            tokens[key] = client.login(email, password, tenant)
        token = tokens[key]
        if token is None:
            print(f"FAIL {label}: login refused")
            failures += 1
            continue
        reply = client.ask(token, question)
        haystack = reply.get("answer", "") + " ".join(
            c.get("document_title", "") + " " + c.get("excerpt", "")
            for c in reply.get("citations", [])
        )
        ok = reply.get("kind") == kind and (expect is None or expect in haystack)
        failures += not ok
        short = reply.get("answer", "").replace("\n", " ")[:120]
        print(f"{'ok ' if ok else 'FAIL'} {label}: kind={reply.get('kind')} | {short}")
    print("all checks passed" if not failures else f"{failures} check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
