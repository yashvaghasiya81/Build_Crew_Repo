"""Live check of the model gateway (spec 021): many people ask at the same moment.

    uv run python scripts/parallel_chat_check.py --users 6

Dev only, synthetic users and questions. Uses about 2 to 3 free model calls per person.
Prints times and outcomes, never a token.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

PASSWORD = os.environ.get("SYNTHETIC_USER_PASSWORD", "changeme")
PEOPLE = [("alice@example.com", "cubegle"), ("bob@example.com", "cubegle"), ("rosa@bakery.example", "bakery")]
QUESTIONS = [
    "What is our leave policy?",
    "How many leave days do I have left?",
    "How many days of sick leave can I take?",
    "Can unused leave be carried into next year?",
    "How many leave days have I taken this year?",
    "Who do I tell when I am sick?",
    "Summarise the leave rules in two sentences.",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:5174/api")
    parser.add_argument("--users", type=int, default=6)
    args = parser.parse_args()
    client = httpx.Client(base_url=args.base, timeout=125)
    tokens = []
    for email, tenant in PEOPLE:
        r = client.post("/auth/login", json={"email": email, "password": PASSWORD, "tenant": tenant})
        r.raise_for_status()
        tokens.append((email, r.json()["access_token"]))
    # A new wording each run, so the saved-answer cache does not answer for the models.
    tag = uuid.uuid4().hex[:4]

    def ask(n: int) -> tuple[int, str, str, float, str]:
        email, token = tokens[n % len(tokens)]
        question = QUESTIONS[n % len(QUESTIONS)]
        started = time.perf_counter()
        r = client.post(
            "/chat",
            json={"question": f"{question} (check {tag}-{n})", "session_id": str(uuid.uuid4())},
            headers={"Authorization": f"Bearer {token}"},
        )
        is_json = r.headers.get("content-type", "").startswith("application/json")
        body = r.json() if is_json else {}
        kind = body.get("kind", f"HTTP {r.status_code}")
        text = " ".join(str(body.get("answer") or body.get("detail")).split())
        return n + 1, email, kind, time.perf_counter() - started, f"{question} -> {text[:90]}"

    with ThreadPoolExecutor(args.users) as pool:
        results = list(pool.map(ask, range(args.users)))
    for n, email, kind, seconds, text in results:
        print(f"{n:>2} {email:<20} {kind:<10} {seconds:5.1f} s  {text}")
    failed = sum(kind.startswith("HTTP") for _, _, kind, _, _ in results)
    print(f"{args.users - failed} of {args.users} got a reply; slowest {max(r[3] for r in results):.1f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
