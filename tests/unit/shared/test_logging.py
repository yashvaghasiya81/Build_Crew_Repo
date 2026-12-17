import json

import pytest

from rag.shared.logging import configure_logging, get_logger


def test_logs_are_json_with_event_and_fields(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    get_logger("test").info("request_done", route="sql", latency_ms=42)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    record = json.loads(line)
    assert record["event"] == "request_done"
    assert record["route"] == "sql"
    assert record["latency_ms"] == 42
    assert record["level"] == "info"
