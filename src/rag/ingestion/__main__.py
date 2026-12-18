"""`python -m rag.ingestion sync`: run one sync and print its report as JSON.

Exit codes: 0 done, 1 aborted or failed, 2 refused (another sync holds the lock).
On any error only the exception's class name is printed: messages and tracebacks can
carry document text, notes or canaries (FR-041).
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
        parser.parse_args(argv)
        report = service.run_sync()
    except SyncRefused:
        print("SyncRefused", file=sys.stderr)
        return 2
    except SystemExit as exc:  # argparse: usage errors carry no data
        return int(exc.code or 0)
    except BaseException as exc:  # noqa: BLE001 - only the class name may leave the process
        print(type(exc).__name__, file=sys.stderr)
        return 1
    print(json.dumps(report.to_dict(), indent=2))
    return 1 if report.aborted else 0


if __name__ == "__main__":
    sys.exit(main())
