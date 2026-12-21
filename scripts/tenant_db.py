"""Give a tenant its own database (spec 020). Runs as the database owner.

    uv run python -m scripts.tenant_db create <slug>   # database rag_<slug>, schema, logins
    uv run python -m scripts.tenant_db move <slug>     # copy its rows there and switch over
    uv run python -m scripts.tenant_db verify <slug>   # rows per table: directory vs own DB
    uv run python -m scripts.tenant_db purge <slug>    # delete its rows from the directory

The owner URL comes from MIGRATION_DATABASE_URL (the same one alembic uses), e.g.
postgresql://rag_owner:<password>@localhost:5432/rag_assistant. Back up first:
docker exec build_crew-postgres-1 pg_dump -U rag_owner -Fc rag_assistant > backups/x.dump

Generated login passwords go to secrets/tenant_app.json (the API) and
secrets/tenant_ingest.json (the ingestion worker); they are never printed.
After `move`, restart api and worker so they pick up the new database.
"""

from __future__ import annotations

import argparse
import os
import sys

from rag.shared.db.provision import ProvisionError, counts, create, move, purge


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("create", "move", "verify", "purge"))
    parser.add_argument("slug")
    args = parser.parse_args()
    owner = os.environ.get("MIGRATION_DATABASE_URL")
    if not owner:
        print("Set MIGRATION_DATABASE_URL to the owner role's URL of the directory database.")
        return 2
    try:
        if args.command == "create":
            print(f"ready: {create(owner, args.slug)} (passwords written to secrets/)")
        elif args.command == "move":
            for table, rows in move(owner, args.slug).items():
                print(f"  {table:20} {rows:6} rows copied")
            print("moved; restart api and worker")
        elif args.command == "verify":
            ok = True
            for table, (here, there) in counts(owner, args.slug).items():
                mark = "ok" if there >= here else "MISSING"
                ok = ok and there >= here
                print(f"  {table:20} directory {here:6}  own database {there:6}  {mark}")
            return 0 if ok else 1
        else:
            for table, rows in purge(owner, args.slug).items():
                print(f"  {table:20} {rows:6} rows deleted from the directory")
    except ProvisionError as exc:
        print(f"refused: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
