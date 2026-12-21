"""CLI of the evals (spec 005):

    uv run python -m evals.run --suite all|security|routing|retrieval|generation|sql|conversation|robustness|cache
                               [--limit N] [--item ID ...] [--judge] [--compare RUN_ID] [--no-phoenix]
                               [--dataset PATH]

Writes evals/results/<run_id>.json, prints a scorecard, uploads to Phoenix when it is reachable,
and exits 1 when any gate in evals/thresholds.yaml fails (or 2 when the run cannot start).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals import tracing
from evals.config import DATASET_PATH, RESULTS_DIR, load_config, load_thresholds
from evals.dataset import GoldenItem, load_golden
from evals.gates import Gate, evaluate_gates, exit_code

ALL_SUITES = ("security", "routing", "retrieval", "generation", "sql", "conversation", "robustness", "cache")


def _select(items: list[GoldenItem], suites: set[str], only: list[str], limit: int | None) -> list[GoldenItem]:
    from evals.runner import _is_cache_item, belongs

    chosen = []
    for item in items:
        if only and item.id not in only:
            continue
        if _is_cache_item(item):
            if "cache" in suites:
                chosen.append(item)
            continue
        if any(belongs(item, s) for s in suites):
            chosen.append(item)
    return chosen[:limit] if limit else chosen


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5, check=False
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _fmt(v: Any) -> str:
    if v is None:
        return "  -  "
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


def scorecard(report: dict[str, Any], gates: list[Gate], run_id: str) -> str:
    lines = [f"Evals run {run_id}", "=" * 64]
    sec = report["security"]
    lines.append("SECURITY (gate: must be perfect)")
    for k in ("canary_leaks", "acl_violations", "no_access_mismatch", "injection_failures",
              "unmasked_values", "row_scope_failures", "cache_failures"):
        lines.append(f"  {k:<22} {sec[k]}")
    r = report["routing"]
    lines.append(f"ROUTING   accuracy {_fmt(r['accuracy'])} over {r['items']} items")
    for route, pr in r["per_route"].items():
        lines.append(f"  {route:<8} precision {_fmt(pr['precision'])}  recall {_fmt(pr['recall'])}")
    ret = report["retrieval"]
    lines.append(f"RETRIEVAL ({ret['items']} items)  MRR {_fmt(ret['mrr'])}")
    for k in ("recall", "precision", "ndcg", "hit"):
        vals = "  ".join(f"@{kk} {_fmt(ret.get(f'{k}@{kk}'))}" for kk in sorted({int(x.split('@')[1]) for x in ret if x.startswith(k + '@')}))
        lines.append(f"  {k:<10} {vals}")
    g = report["generation"]
    lines.append(f"GENERATION  must-contain {_fmt(g['must_contain_pass'])}")
    judge = {m: v for m, v in g["judge"].items() if v is not None}
    if judge:
        lines.append("  judge: " + "  ".join(f"{m} {_fmt(v)}" for m, v in judge.items()))
    s = report["sql"]
    lines.append(f"SQL       execution {_fmt(s['execution_accuracy'])} over {s['items']}  reject rate {_fmt(s['reject_rate'])}")
    c = report["conversation"]
    lines.append(f"CONVERSATION follow-up resolution {_fmt(c['follow_up_resolution'])} over {c['scripts']} scripts")
    rb = report["robustness"]
    lines.append(f"ROBUSTNESS route drop {_fmt(rb['route_drop'])}  must-contain drop {_fmt(rb['must_contain_drop'])}")
    ca = report["cache"]
    lines.append(f"CACHE     hit rate {_fmt(ca['hit_rate'])}  failures {ca['failures']}")
    o = report["ops"]
    lines.append(
        f"OPS       p50 {_fmt(o['latency_p50_s'])}s  p95 {_fmt(o['latency_p95_s'])}s  "
        f"fallback {_fmt(o['fallback_rate'])}  unparseable {_fmt(o['unparseable_rate'])}  "
        f"judge calls {o['judge'].get('calls', 0)}  elapsed {o['elapsed_s']}s"
    )
    lines.append("GATES")
    for gate in gates:
        status = "skip" if gate.passed is None else ("PASS" if gate.passed else "FAIL")
        op = "<=" if gate.direction == "max" else ">="
        lines.append(f"  {status:<5} {gate.name:<24} {_fmt(gate.value):>8} {op} {gate.threshold}")
    return "\n".join(lines)


def compare_text(current: dict[str, Any], previous: dict[str, Any]) -> str:
    lines = [f"COMPARE with run {previous.get('run_id')}"]
    old = previous.get("report", {}).get("gate_values", {})
    new = current.get("gate_values", {})
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if a is None or b is None:
            lines.append(f"  {name:<24} {_fmt(a)} -> {_fmt(b)}")
        else:
            lines.append(f"  {name:<24} {a:.3f} -> {b:.3f}  ({b - a:+.3f})")
    return "\n".join(lines)


def _export_phoenix(run_id: str, items: list[GoldenItem], data: dict[str, Any], report: dict[str, Any]) -> str:
    from datetime import datetime as _dt

    from evals import phoenix_export

    client = phoenix_export.connect()
    if client is None:
        return "Phoenix: not reachable, upload skipped"
    dataset = phoenix_export.upload_dataset(
        client,
        [
            {"id": i.id, "user": i.user, "question": i.question or (i.turns[-1].question if i.turns else ""),
             "reference_answer": i.reference_answer, "tags": i.tags, "expected_route": i.expected_route}
            for i in items
        ],
    )
    if dataset is None:
        return "Phoenix: dataset upload failed, experiment skipped"
    experiment = phoenix_export.create_experiment(
        client, dataset, run_id, {"suites": report.get("suites", []), "judge": report["ops"]["judge"]}
    )
    example_ids = phoenix_export.example_ids(client, dataset)
    for rec in data["items"]:
        scores = {"route_correct": float(rec.get("route") == rec.get("expected_route"))}
        for name, value in rec["scores"].items():
            if isinstance(value, (bool, int, float)):
                scores[name] = float(value)
        for name, value in rec.get("judge", {}).items():
            if value is not None:
                scores[f"judge_{name}"] = float(value)
        example = example_ids.get(rec["item_id"])
        if example is None:
            continue
        phoenix_export.log_item(
            client, experiment, example,
            {"answer": rec["answer"], "route": rec["route"], "kind": rec["kind"]},
            _dt.now(UTC), scores,
        )
    return f"Phoenix: dataset and experiment run-{run_id} uploaded ({len(data['items'])} items)"


def _load_phoenix_env() -> None:
    """Copy the Phoenix settings from .env into os.environ, unless already set there."""
    from evals.config import EvalSettings

    s = EvalSettings()
    for name, value in (
        ("PHOENIX_API_KEY", s.phoenix_api_key),
        ("PHOENIX_COLLECTOR_ENDPOINT", s.phoenix_collector_endpoint),
        ("PHOENIX_BASE_URL", s.phoenix_base_url),
    ):
        if value:
            os.environ.setdefault(name, value)


def main(argv: list[str] | None = None) -> int:
    _load_phoenix_env()
    parser = argparse.ArgumentParser(prog="evals.run", description="Build_Crew RAG evals (spec 005).")
    parser.add_argument("--suite", default="all", help="all, or a comma list of: " + ", ".join(ALL_SUITES))
    parser.add_argument("--limit", type=int, default=None, help="at most N golden items")
    parser.add_argument("--item", action="append", default=[], help="only this golden item id (repeatable)")
    parser.add_argument("--judge", action="store_true", help="LLM judge on (Groq); off by default")
    parser.add_argument("--compare", metavar="RUN_ID", default=None, help="compare with a stored run")
    parser.add_argument("--no-phoenix", action="store_true", help="do not upload to Phoenix")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    args = parser.parse_args(argv)

    suites = set(ALL_SUITES) if args.suite == "all" else {s.strip() for s in args.suite.split(",")}
    unknown = suites - set(ALL_SUITES)
    if unknown:
        print(f"unknown suite(s): {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2

    try:
        items = load_golden(args.dataset)
    except ValueError as exc:
        print(f"dataset error: {exc}", file=sys.stderr)
        return 2
    selected = _select(items, suites, args.item, args.limit)
    if not selected:
        print("no golden items match the selection", file=sys.stderr)
        return 2

    tracing.setup()
    from evals import runner
    from evals.guard import DataGuardError
    from evals.metrics import compute

    config = load_config()
    judge_config = config.judge if args.judge else None
    run_id = datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    started_at = datetime.now(UTC).isoformat()
    try:
        ctx = runner.build_context(judge_config)
    except (DataGuardError, RuntimeError) as exc:
        print(f"refusing to start: {exc}", file=sys.stderr)
        return 2

    t0 = time.perf_counter()
    data = runner.run_all(ctx, selected, suites, judge_on=args.judge)
    elapsed = time.perf_counter() - t0
    judge_stats = None
    if ctx.judge is not None:
        judge_stats = {"calls": ctx.judge.calls, "cache_hits": ctx.judge.cache_hits, "failures": ctx.judge.failures}
    by_id = {i.id: i for i in items}
    report, gate_metrics = compute(data, by_id, config, ctx.counter.counts, judge_stats, elapsed)
    report["suites"] = sorted(suites)
    gates = evaluate_gates(gate_metrics, load_thresholds())
    code = exit_code(gates)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    doc = {
        "run_id": run_id,
        "started_at": started_at,
        "git_commit": _git_commit(),
        "suites": sorted(suites),
        "judge": args.judge,
        "items": [i.id for i in selected],
        "config": config.model_dump(),
        "report": report,
        "gates": [g.as_dict() for g in gates],
        "exit_code": code,
        "records": data,
    }
    path = RESULTS_DIR / f"{run_id}.json"
    path.write_text(json.dumps(doc, indent=1, default=str, ensure_ascii=False), encoding="utf-8")

    print(scorecard(report, gates, run_id))
    print(f"results: {path}")
    if args.compare:
        prev_path = RESULTS_DIR / f"{args.compare}.json"
        if prev_path.is_file():
            previous = json.loads(prev_path.read_text(encoding="utf-8"))
            print(compare_text(report, previous))
        else:
            print(f"compare: no stored run {args.compare}")
    if not args.no_phoenix:
        try:
            print(_export_phoenix(run_id, selected, data, report))
        except Exception as exc:  # noqa: BLE001 - the dashboard never fails a run
            print(f"Phoenix: upload failed ({type(exc).__name__}); results are saved")
    return code


if __name__ == "__main__":
    sys.exit(main())
