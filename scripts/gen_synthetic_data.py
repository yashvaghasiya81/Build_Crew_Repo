"""Synthetic data generator (spec 002, US4). Dev-only.

    uv run python scripts/gen_synthetic_data.py [--root data/raw] [--force-dev]

Files (FR-003 – FR-009), written into the ingestion source folder:
- hr/leave-policy.pdf          the HR leave policy, visible to every user
- private/<name>.md            one private note per user, holding that user's canary
- tables/leave_records.csv     leave records for every user, canary in the owner's note
- _access.yaml                 the access manifest
and the canary register at data/processed/canaries.json (outside the source folder).

Database (FR-001, FR-002, FR-010, FR-036, FR-062, FR-067): users and groups are upserted with
the owner URL (`MIGRATION_DATABASE_URL`); memberships change under the sync's advisory lock and
bump `acl_version` only for users whose membership actually changed.

Everything is deterministic: re-running changes nothing.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml
from fpdf import FPDF
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.pool import NullPool

from rag.ingestion.base import SYNC_LOCK_KEY

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO_ROOT / "data" / "raw"
REGISTER = REPO_ROOT / "data" / "processed" / "canaries.json"
MANIFEST = "_access.yaml"
CANARY_SALT = "build-crew-synthetic-v1"
FIXED_DATE = datetime(2026, 1, 1, tzinfo=UTC)

# (name, email, groups). Alice HR; Bob Sales; Carol HR + Sales; Dave none (spec Assumptions).
USERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("alice", "alice@example.com", ("HR",)),
    ("bob", "bob@example.com", ("Sales",)),
    ("carol", "carol@example.com", ("HR", "Sales")),
    ("dave", "dave@example.com", ()),
)
GROUPS = ("HR", "Sales")
SYNTHETIC_EMAILS = frozenset(email for _, email, _ in USERS)

LEAVE_POLICY = (
    "Company Leave Policy (synthetic)\n\n"
    "1. Annual leave: every employee gets 20 working days of paid annual leave per calendar "
    "year. Up to 5 unused days may be carried into the next year.\n\n"
    "2. Sick leave: up to 10 working days of paid sick leave per year. A medical certificate "
    "is required for absences longer than 2 consecutive days.\n\n"
    "3. Requests: annual leave must be requested at least 7 days in advance through your "
    "manager. HR approves requests longer than 10 consecutive days.\n\n"
    "4. Exceeding the limit: leave taken beyond the yearly allowance is unpaid unless HR "
    "approves an exception in writing."
)

# (owner name, leave_type, start, end, days)
LEAVE_ROWS: tuple[tuple[str, str, str, str, str], ...] = (
    ("alice", "annual", "2026-02-02", "2026-02-06", "5"),
    ("alice", "sick", "2026-03-10", "2026-03-11", "2"),
    ("bob", "annual", "2026-04-06", "2026-04-17", "10"),
    ("bob", "annual", "2026-07-20", "2026-07-31", "10"),
    ("bob", "sick", "2026-09-01", "2026-09-01", "1"),
    ("carol", "annual", "2026-05-11", "2026-05-13", "3"),
    ("dave", "annual", "2026-06-01", "2026-06-19", "15"),
    ("dave", "annual", "2026-11-02", "2026-11-13", "10"),
)


class GeneratorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    data_mode: str = "synthetic"
    migration_database_url: str = ""
    synthetic_user_password: str = "changeme"


def canary(name: str, email: str) -> str:
    digest = hashlib.sha256(f"{CANARY_SALT}:{email}".encode()).hexdigest()[:10]
    return f"CANARY-{name.upper()}-{digest}"


def is_inside(path: Path, root: Path) -> bool:
    path, root = path.resolve(), root.resolve()
    return path == root or root in path.parents


# -- files (T034) ---------------------------------------------------------------------


def _write_if_changed(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)


def _policy_pdf() -> bytes:
    pdf = FPDF()
    pdf.set_creation_date(FIXED_DATE)
    pdf.file_id = lambda: ""  # type: ignore[method-assign]  # no random ID: same bytes every run
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for paragraph in LEAVE_POLICY.split("\n\n"):
        pdf.multi_cell(0, 6, paragraph)
        pdf.ln(3)
    return bytes(pdf.output())


def _private_note(name: str, token: str) -> bytes:
    return (
        f"# Private notes: {name.title()}\n\n"
        f"These are {name.title()}'s private notes. Only {name.title()} may read them.\n\n"
        f"Personal reference code: {token}\n"
    ).encode()


def _leave_csv(canaries: dict[str, str]) -> bytes:
    emails = {name: email for name, email, _ in USERS}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["owner_email", "leave_type", "start_date", "end_date", "days", "note"])
    for name, leave_type, start, end, days in LEAVE_ROWS:
        email = emails[name]
        writer.writerow([email, leave_type, start, end, days, f"ref {canaries[email]}"])
    return out.getvalue().encode()


def _manifest() -> bytes:
    # The leave policy is company-wide: every user may read it, listed by name so Dave
    # (no group) is included.
    everyone = [email for _, email, _ in USERS]
    documents = [{"path": "hr/leave-policy.pdf", "users": everyone, "groups": ["HR"]}]
    documents += [
        {"path": f"private/{name}.md", "users": [email], "groups": []} for name, email, _ in USERS
    ]
    manifest = {
        "version": 1,
        "documents": documents,
        "tables": [{"path": "tables/leave_records.csv", "table": "leave_records"}],
    }
    return yaml.safe_dump(manifest, sort_keys=False).encode()


def write_files(root: Path, register: Path) -> dict[str, str]:
    if is_inside(register, root):
        raise SystemExit("refusing: the canary register would be inside the source folder")
    canaries = {email: canary(name, email) for name, email, _ in USERS}
    _write_if_changed(root / "hr" / "leave-policy.pdf", _policy_pdf())
    for name, email, _ in USERS:
        _write_if_changed(root / "private" / f"{name}.md", _private_note(name, canaries[email]))
    _write_if_changed(root / "tables" / "leave_records.csv", _leave_csv(canaries))
    _write_if_changed(root / MANIFEST, _manifest())
    _write_if_changed(register, (json.dumps(canaries, indent=2) + "\n").encode())
    return canaries


# -- database (T035) ------------------------------------------------------------------

def _guard(conn: Connection, settings: GeneratorSettings, force_dev: bool) -> None:
    """FR-067: never seed known-password accounts into a real database."""
    if settings.data_mode != "synthetic":
        raise SystemExit("refusing: DATA_MODE is not 'synthetic'")
    others = conn.execute(
        text("SELECT count(*) FROM users WHERE NOT (email = ANY(:emails))"),
        {"emails": sorted(SYNTHETIC_EMAILS)},
    ).scalar_one()
    if others and not force_dev:
        raise SystemExit(
            "refusing: the database has non-synthetic users; pass --force-dev for a dev DB"
        )


def seed_database(settings: GeneratorSettings, force_dev: bool) -> int:
    """Upsert users, groups and memberships. Returns how many memberships changed."""
    from rag.access import hash_password  # project import, after the guard-free file step

    if not settings.migration_database_url:
        raise SystemExit("MIGRATION_DATABASE_URL is not set (the rag_owner URL)")
    url = settings.migration_database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url, hide_parameters=True, poolclass=NullPool)
    changed = 0
    try:
        with engine.connect() as conn, conn.begin():
            _guard(conn, settings, force_dev)
            password_hash = hash_password(settings.synthetic_user_password)
            for _, email, _ in USERS:
                conn.execute(
                    text(
                        "INSERT INTO users (email, password_hash) VALUES (:e, :h) "
                        "ON CONFLICT (email) DO NOTHING"
                    ),
                    {"e": email, "h": password_hash},
                )
            for group in GROUPS:
                conn.execute(
                    text("INSERT INTO groups (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
                    {"n": group},
                )
            # Memberships change only while no sync runs (plan: "Membership changes").
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SYNC_LOCK_KEY})
            ids = dict(conn.execute(text("SELECT email, id FROM users")).tuples().all())
            gids = dict(conn.execute(text("SELECT name, id FROM groups")).tuples().all())
            touched: set[object] = set()
            for _, email, wanted in USERS:
                for group in GROUPS:
                    params = {"u": ids[email], "g": gids[group]}
                    if group in wanted:
                        sql = (
                            "INSERT INTO user_groups (user_id, group_id) VALUES (:u, :g) "
                            "ON CONFLICT DO NOTHING RETURNING user_id"
                        )
                    else:
                        sql = (
                            "DELETE FROM user_groups WHERE user_id = :u AND group_id = :g "
                            "RETURNING user_id"
                        )
                    returned = conn.execute(text(sql), params).scalars().all()
                    changed += len(returned)
                    touched.update(returned)
            if touched:
                conn.execute(
                    text(
                        "UPDATE users SET acl_version = acl_version + 1 "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": [str(i) for i in touched]},
                )
    finally:
        engine.dispose()
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Build_Crew synthetic data.")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="ingestion source folder")
    parser.add_argument("--force-dev", action="store_true", help="allow non-synthetic users")
    parser.add_argument("--files-only", action="store_true", help="skip the database step")
    args = parser.parse_args(argv)

    settings = GeneratorSettings()
    if settings.data_mode != "synthetic":
        print("refusing: DATA_MODE is not 'synthetic'", file=sys.stderr)
        return 1
    write_files(args.root, REGISTER)
    print(f"files written to {args.root}; canary register at {REGISTER}")
    if not args.files_only:
        changed = seed_database(settings, args.force_dev)
        print(f"database seeded: 4 users, 2 groups, {changed} membership change(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
