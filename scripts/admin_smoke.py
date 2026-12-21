"""Live admin-panel smoke (spec 017) through the gateway. Dev only, synthetic users and data.

    uv run --env-file .env python scripts/admin_smoke.py --insecure

Signs in with the synthetic password (SYNTHETIC_USER_PASSWORD, default "changeme"):
- bob (member) gets 403 on the admin API; erin (Acme admin) sees no Cubegle user and gets 404
  for Cubegle ids;
- alice (Cubegle admin) makes a group, puts dave in it, uploads a document for that group; the
  ingestion sync (`python -m rag.ingestion sync --source upload`, run here with `.env.ingest`)
  ingests it; dave's answer cites it; after alice deletes it, dave no longer gets it;
- a newly allowed website passes CORS within about a minute, then the setting is restored;
- usage returns per-day counts.
Leaves nothing behind. Never prints a token.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import uuid
from typing import Any

import httpx

PASSWORD = os.environ.get("SYNTHETIC_USER_PASSWORD", "changeme")
WORD = "quokkafern"


class Check:
    failures = 0

    @classmethod
    def that(cls, ok: bool, label: str, detail: str = "") -> bool:
        cls.failures += not ok
        print(f"{'ok ' if ok else 'FAIL'} {label}{(' | ' + detail) if detail else ''}")
        return ok


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="https://localhost")
    p.add_argument("--insecure", action="store_true")
    args = p.parse_args(argv)
    api = args.base.rstrip("/") + "/api"
    http = httpx.Client(base_url=api, verify=not args.insecure, timeout=180)

    def login(email: str, tenant: str | None = None) -> dict[str, str]:
        body: dict[str, Any] = {"email": email, "password": PASSWORD}
        if tenant:
            body["tenant"] = tenant
        r = http.post("/auth/login", json=body)
        r.raise_for_status()
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def ask(h: dict[str, str], q: str) -> dict[str, Any]:
        return dict(
            http.post(
                "/chat", headers=h, json={"question": q, "session_id": str(uuid.uuid4())}
            ).json()
        )

    alice, bob, dave = (
        login("alice@example.com"),
        login("bob@example.com"),
        login("dave@example.com"),
    )
    erin = login("erin@acme.example", "acme")

    Check.that(
        http.get("/auth/me", headers=alice).json()["role"] == "admin", "alice is admin (from DB)"
    )
    codes = {
        http.get(path, headers=bob).status_code
        for path in (
            "/admin/users",
            "/admin/groups",
            "/admin/documents",
            "/admin/widget",
            "/admin/usage",
        )
    }
    Check.that(codes == {403}, "bob (member) gets 403 on admin routes", str(codes))

    users = http.get("/admin/users", headers=alice).json()
    alice_id = next(u["id"] for u in users if u["email"] == "alice@example.com")
    dave_id = next(u["id"] for u in users if u["email"] == "dave@example.com")
    acme_users = http.get("/admin/users", headers=erin).json()
    Check.that(
        all(u["email"].endswith("@acme.example") for u in acme_users),
        "erin sees only Acme users",
        f"{len(acme_users)} users",
    )
    r = http.patch(f"/admin/users/{alice_id}", headers=erin, json={"disabled": True})
    Check.that(r.status_code == 404, "erin cannot change alice (404)", str(r.status_code))

    tag = uuid.uuid4().hex[:6]
    group = http.post("/admin/groups", headers=alice, json={"name": f"Smoke {tag}"}).json()["id"]
    http.put(f"/admin/groups/{group}/members/{dave_id}", headers=alice).raise_for_status()
    name = f"smoke-{tag}.md"
    text = f"# The {WORD} policy\n\nThe {WORD} policy says every desk gets one green plant, watered on Fridays.\n"
    up = http.post(
        "/admin/documents",
        headers=alice,
        files={"file": (name, text.encode(), "text/markdown")},
        data={"groups": group},
    )
    Check.that(
        up.status_code == 202, "alice uploads a document for her new group", str(up.status_code)
    )

    sync = subprocess.run(
        [
            "uv",
            "run",
            "--env-file",
            ".env.ingest",
            "python",
            "-m",
            "rag.ingestion",
            "sync",
            "--source",
            "upload",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=600,
    )
    Check.that(sync.returncode == 0, "ingestion sync of uploads", sync.stderr.strip()[-120:])
    doc = next(
        (d for d in http.get("/admin/documents", headers=alice).json() if d["title"] == name), None
    )
    Check.that(
        bool(doc) and doc["status"] == "ingested",
        "upload shows as ingested",
        str(doc and doc["status"]),
    )

    reply = ask(dave, f"What does the {WORD} policy say?")
    cited = any(name in c["document_title"] for c in reply.get("citations", []))
    Check.that(
        reply["kind"] == "answer" and cited,
        "dave (in the group) gets it, cited",
        reply.get("answer", "")[:90],
    )
    other = ask(bob, f"What does the {WORD} policy say?")
    Check.that(
        not any(name in c["document_title"] for c in other.get("citations", [])),
        "bob (not in the group) does not get it",
        other["kind"],
    )

    if doc:
        http.delete(f"/admin/documents/{doc['id']}", headers=alice).raise_for_status()
    after = ask(dave, f"What does the {WORD} policy say?")
    Check.that(
        not any(name in c["document_title"] for c in after.get("citations", [])),
        "after delete, dave no longer gets it",
        after["kind"],
    )
    http.delete(f"/admin/groups/{group}", headers=alice).raise_for_status()

    widget = http.get("/admin/widget", headers=alice).json()
    Check.that(
        "/widget.js" in widget["snippet"] and widget["widget_key"] in widget["snippet"],
        "widget snippet",
    )
    site = f"https://smoke-{tag}.example"
    keep = widget["allowed_origins"]
    http.put(
        "/admin/widget",
        headers=alice,
        json={"allowed_origins": [*keep, site], "title": widget["title"], "color": widget["color"]},
    ).raise_for_status()
    pre = {"Access-Control-Request-Method": "POST", "Origin": site}
    allowed, start = False, time.monotonic()
    while time.monotonic() - start < 75 and not allowed:
        allowed = (
            http.options("/chat", headers=pre).headers.get("access-control-allow-origin") == site
        )
        if not allowed:
            time.sleep(5)
    Check.that(
        allowed, "newly allowed website passes CORS", f"after {time.monotonic() - start:.0f}s"
    )
    stranger = http.options("/chat", headers={**pre, "Origin": "https://stranger.example"})
    Check.that(
        "access-control-allow-origin" not in stranger.headers, "unknown website refused by CORS"
    )
    http.put(
        "/admin/widget",
        headers=alice,
        json={"allowed_origins": keep, "title": widget["title"], "color": widget["color"]},
    ).raise_for_status()

    usage = http.get("/admin/usage", headers=alice).json()
    Check.that(
        isinstance(usage, list) and bool(usage) and "questions" in usage[-1],
        "usage per day",
        str(usage[-1] if usage else None),
    )

    print(
        "all admin checks passed"
        if not Check.failures
        else f"{Check.failures} admin check(s) failed"
    )
    return 1 if Check.failures else 0


if __name__ == "__main__":
    sys.exit(main())
