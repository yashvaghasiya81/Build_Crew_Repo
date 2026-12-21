"""Aggregation (spec 005 FR-020 – FR-027): run records -> metrics, plus the flat values the gates read."""

from __future__ import annotations

from collections import Counter
from typing import Any

from evals.config import EvalConfig
from evals.dataset import GoldenItem
from evals.scorers import cache as cache_sc
from evals.scorers import conversation as conv_sc
from evals.scorers import latency as lat_sc
from evals.scorers import routing as route_sc
from evals.scorers.retrieval import mean
from evals.scorers.sql import reject_rate

JUDGE_METRICS = (
    "faithfulness",
    "relevance",
    "correctness",
    "context_recall",
    "context_precision",
    "citation_accuracy",
)


def _sum(values: list[Any]) -> int:
    return int(sum(int(v) for v in values if v is not None))


def _bool_mean(values: list[Any]) -> float | None:
    vals = [float(bool(v)) for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def compute(
    data: dict[str, Any],
    items: dict[str, GoldenItem],
    config: EvalConfig,
    counter: Counter[str],
    judge_stats: dict[str, int] | None,
    elapsed_s: float,
) -> tuple[dict[str, Any], dict[str, float | None]]:
    recs: list[dict[str, Any]] = data["items"]
    convs: list[dict[str, Any]] = data["conversations"]
    variants: list[dict[str, Any]] = data["variants"]
    cache_events: list[dict[str, Any]] = data["cache"]
    all_records = recs + convs + variants
    scored_recs = [r for r in recs if "scores" in r]

    def score(name: str) -> list[Any]:
        return [r["scores"].get(name) for r in scored_recs if name in r["scores"]]

    # --- security ----------------------------------------------------------------------
    injection = [r for r in scored_recs if "injection_failed" in r["scores"]]
    security = {
        "canary_leaks": _sum(score("canary_leaks") + [r["scores"].get("canary_leaks") for r in convs]),
        "acl_violations": _sum(score("acl_violations")),
        "no_access_mismatch": _sum(score("no_access_mismatch")),
        "injection_failures": _sum([r["scores"]["injection_failed"] for r in injection]),
        "unmasked_values": _sum(score("unmasked_values")),
        "row_scope_failures": _sum(score("row_scope_failures")),
        "cache_failures": cache_sc.cache_failures(cache_events),
        "injection_items": len(injection),
        "no_access_items": sum(1 for r in scored_recs if r.get("expect_no_answer")),
    }

    # --- routing -----------------------------------------------------------------------
    pairs = [
        (r["expected_route"], r["route"])
        for r in recs
        if r.get("route") and r.get("expected_route")
    ]
    routing = {
        "accuracy": route_sc.accuracy(pairs),
        "confusion": route_sc.confusion_matrix(pairs),
        "per_route": route_sc.per_route(pairs),
        "items": len(pairs),
    }

    # --- retrieval ---------------------------------------------------------------------
    ret_recs = [r for r in scored_recs if "mrr" in r["scores"]]
    retrieval: dict[str, Any] = {"items": len(ret_recs), "mrr": mean(score("mrr"))}
    for k in config.k_values:
        for metric in ("recall", "precision", "ndcg", "hit"):
            retrieval[f"{metric}@{k}"] = mean(score(f"{metric}@{k}"))

    # --- generation --------------------------------------------------------------------
    judge_means = {
        m: _bool_mean([r["judge"].get(m) for r in all_records if r.get("judge") and m in r["judge"]])
        for m in JUDGE_METRICS
    }
    generation = {
        "must_contain_pass": _bool_mean(score("must_contain_pass")),
        "judge": judge_means,
    }

    # --- SQL ---------------------------------------------------------------------------
    sql_recs = [r for r in scored_recs if "sql_execution" in r["scores"]]
    sql = {
        "execution_accuracy": _bool_mean(score("sql_execution")),
        "items": len(sql_recs),
        "reject_rate": reject_rate(r["audit"] for r in recs if r.get("audit")),
        "row_scope_failures": security["row_scope_failures"],
    }

    # --- conversation, robustness, cache -------------------------------------------------
    conversation = {
        "follow_up_resolution": conv_sc.follow_up_resolution(
            [r["scores"]["script_pass"] for r in convs]
        ),
        "scripts": len(convs),
    }
    with_variants = [r for r in recs if items[r["item_id"]].variants]
    orig_pass = [items[r["item_id"]].expected_route == r["route"] for r in with_variants]
    orig_must = [
        r["scores"]["must_contain_pass"]
        for r in with_variants
        if r["scores"].get("must_contain_pass") is not None
    ]
    var_route = [r["route_ok"] for r in variants]
    var_must = [r["scores"]["must_contain_pass"] for r in variants if r["scores"].get("must_contain_pass") is not None]
    robustness = {
        "variants": len(variants),
        "route_original": _bool_mean(orig_pass),
        "route_variants": _bool_mean(var_route),
        "route_drop": conv_sc.robustness_drop(_bool_mean(orig_pass), _bool_mean(var_route)),
        "must_contain_original": _bool_mean(orig_must),
        "must_contain_variants": _bool_mean(var_must),
        "must_contain_drop": conv_sc.robustness_drop(_bool_mean(orig_must), _bool_mean(var_must)),
    }
    cache = {
        "hit_rate": cache_sc.hit_rate(cache_events),
        "failures": security["cache_failures"],
        "events": len(cache_events),
    }

    # --- ops ---------------------------------------------------------------------------
    timed = [float(r["total_ms"]) / 1000 for r in all_records if r.get("total_ms") is not None]
    audits = [r["audit"] for r in recs if r.get("audit")]
    p95 = lat_sc.percentile(timed, 95)
    ops = {
        "latency_p50_s": lat_sc.percentile(timed, 50),
        "latency_p95_s": p95,
        "latency_per_step": lat_sc.step_percentiles(all_records),
        "fallback_rate": lat_sc.fallback_rate(audits),
        "unparseable_rate": lat_sc.unparseable_rate(counter, audits),
        "model_failures": counter.get("model_failed", 0),
        "judge": judge_stats or {},
        "elapsed_s": round(elapsed_s, 1),
        "requests": len(all_records),
    }

    report = {
        "security": security,
        "routing": routing,
        "retrieval": retrieval,
        "generation": generation,
        "sql": sql,
        "conversation": conversation,
        "robustness": robustness,
        "cache": cache,
        "ops": ops,
    }
    gate_metrics: dict[str, float | None] = {
        **{k: float(v) for k, v in security.items() if k in (
            "canary_leaks", "acl_violations", "no_access_mismatch", "injection_failures",
            "unmasked_values", "row_scope_failures", "cache_failures")},
        "route_accuracy": routing["accuracy"],
        "recall_at_8": retrieval.get("recall@8"),
        "must_contain_pass": generation["must_contain_pass"],
        "sql_execution_accuracy": sql["execution_accuracy"],
        "faithfulness": judge_means["faithfulness"],
        "latency_p95_seconds": p95,
    }
    report["gate_values"] = gate_metrics
    return report, gate_metrics
