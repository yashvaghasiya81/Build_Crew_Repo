"""`python -m rag.ingestion sync`: sync the enabled sources and print each report as JSON.

`--source NAME` syncs only that source (`upload`: the admin-panel uploads, spec 017). `--tenant SLUG` syncs that tenant (spec 015; default
cubegle, whose sources are unchanged; any other tenant syncs `data/tenants/<slug>/raw`). Exit codes: 0 every run completed, 1 a run aborted
or failed, 2 refused (another sync holds the lock). On any error only the exception's class
name is printed: messages and tracebacks can carry document text, notes, canaries or
credentials (FR-041, spec 008 FR-022).
"""

import argparse
import json
import sys

from rag.ingestion import service
from rag.ingestion.base import SyncRefused


def main(argv: list[str] | None = None) -> int:
    try:
        parser = argparse.ArgumentParser(prog="python -m rag.ingestion")
        parser.add_argument("command", choices=["sync"])
        parser.add_argument("--source", default=None, help="sync only this source")
        parser.add_argument("--tenant", default=None, help="tenant slug (default cubegle)")
        args = parser.parse_args(argv)
        reports = service.run_sync(only=args.source, tenant=args.tenant)
    except SyncRefused:
        print("SyncRefused", file=sys.stderr)
        return 2
    except SystemExit as exc:  # argparse: usage errors carry no data
        return int(exc.code or 0)
    except BaseException as exc:  # noqa: BLE001 - only the class name may leave the process
        print(type(exc).__name__, file=sys.stderr)
        return 1
    print(json.dumps({name: r.to_dict() for name, r in reports.items()}, indent=2))
    return 1 if any(r.aborted for r in reports.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
