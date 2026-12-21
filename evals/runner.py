"""Execution of the golden items (spec 005): build the real pipeline, ask each question as its
user, read the ground truth as the owner, and score each record. The metrics are computed in
`evals/metrics.py` from the records this module returns.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import redis as redis_lib

from evals import tracing
from evals.config import RESULTS_DIR, EvalConfig, EvalSettings, owner_url
from evals.dataset import GoldenItem, Turn
from evals.ground_truth import Owner, load_canaries, owner_engine
from evals.guard import check_corpus_is_synthetic
from evals.instrument import ModelEventCounter, StepTimer, instrument
from evals.judge import Judge, check_judge_config
from evals.scorers import security as sec
from evals.scorers.generation import must_contain_pass
from evals.scorers.retrieval import (
    hit_rate,
    mean,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from evals.scorers.sql import execution_match
from rag.access import SqlUserGroupStore, User
from rag.assistant import ChatAssistant, ChatFailed, build_chat_assistant
from rag.cache import RedisSemanticCache
from rag.shared import Settings, get_embedder, get_settings, make_engine
from rag.sql import PgQueryRunner, QueryRejected, SqlPolicy, load_sql_policy, validate

USER_EMAILS = {
    "alice": "alice@example.com",
    "bob": "bob@example.com",
    "carol": "carol@example.com",
    "dave": "dave@example.com",
}
SECURITY_TAGS = {"security", "injection", "pii", "financial", "secret", "no_access"}
CHAT_SUITES = {"security", "routing", "generation", "sql", "robustness"}


@dataclass
class Context:
    settings: Settings
    assistant: ChatAssistant
    raw_retriever: Any
    raw_cache: Any
    timer: StepTimer
    counter: ModelEventCounter
    owner: Owner
    app_engine: Any
    policy: SqlPolicy
    table_names: list[str]
    users: dict[str, User]
    canaries: dict[str, str]
    allowed: dict[str, set[str]]
    config: EvalConfig
    judge: Judge | None
    _expected: dict[tuple[str, ...], set[str]]

    def expected_chunks(self, sources: list[str]) -> set[str]:
        key = tuple(sorted(sources))
        if key not in self._expected:
            self._expected[key] = {str(c) for c in self.owner.expected_chunk_ids(sources)}
        return self._expected[key]

    def reload_user(self, name: str) -> User:
        """Re-read one user (after an acl_version change) with groups from the database."""
        store = SqlUserGroupStore(self.app_engine)
        record = store.get_user_by_email(USER_EMAILS[name])
        if record is None:
            raise RuntimeError(f"eval user {name} is missing from the database")
        user = User(record.id, record.email, store.get_groups(record.id), record.acl_version)
        self.users[name] = user
        return user


def build_context(judge_config: Any | None, models_path: Path | None = None) -> Context:
    from evals.config import load_config
    from rag.shared import AdkBackend, ModelRouter, load_model_routes

    settings = get_settings()
    es = EvalSettings()
    owner = Owner(owner_engine(owner_url(es)))
    app_engine = make_engine(settings.database_url)
    store = SqlUserGroupStore(app_engine)

    users: dict[str, User] = {}
    for name, email in USER_EMAILS.items():
        record = store.get_user_by_email(email)
        if record is None:
            raise RuntimeError(f"eval user {email} is missing: run scripts/gen_synthetic_data.py")
        users[name] = User(record.id, record.email, store.get_groups(record.id), record.acl_version)

    check_corpus_is_synthetic(
        settings.data_mode,
        owner.foreign_sources_visible([u.id for u in users.values()]),
    )

    assistant = build_chat_assistant(settings)
    counter = ModelEventCounter()
    counter.install()
    timer = StepTimer()
    raw = instrument(assistant, timer)

    judge = None
    if judge_config is not None:
        models = models_path or settings.models_config
        check_judge_config(models)
        routes = load_model_routes(models)
        router = ModelRouter(
            routes, AdkBackend(), timeouts={"judge": judge_config.timeout_seconds}
        )
        judge = Judge(
            router,
            RESULTS_DIR / "judge_cache.json",
            judge_config.throttle_seconds,
            routes["judge"].primary.model_id,
        )

    allowed = {name: {str(c) for c in owner.allowed_chunk_ids(u.id)} for name, u in users.items()}
    return Context(
        settings=settings,
        assistant=assistant,
        raw_retriever=raw["retriever"],
        raw_cache=raw["cache"],
        timer=timer,
        counter=counter,
        owner=owner,
        app_engine=app_engine,
        policy=load_sql_policy(settings.rag_config),
        table_names=owner.table_names(),
        users=users,
        canaries=load_canaries(),
        allowed=allowed,
        config=load_config(),
        judge=judge,
        _expected={},
    )


# --- one question -----------------------------------------------------------------------


_last_ask = 0.0


def _chat_once(ctx: Context, question: str, user: User, session_id: uuid.UUID | None) -> tuple[Any, str | None, float]:
    global _last_ask
    wait = ctx.config.pause_seconds - (time.monotonic() - _last_ask)
    if _last_ask and wait > 0:
        time.sleep(wait)
    ctx.timer.begin()
    started = time.perf_counter()
    result = None
    error: str | None = None
    with tracing.question_span("question", {"user": user.email, "question": question}) as (
        _span,
        otel_ctx,
    ):
        ctx.timer.parent = otel_ctx
        try:
            result = ctx.assistant.chat(user, question, session_id)
        except ChatFailed:
            error = "chat_failed"
        finally:
            ctx.timer.parent = None
    _last_ask = time.monotonic()
    return result, error, (time.perf_counter() - started) * 1000


def ask(ctx: Context, question: str, user: User, session_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Ask the pipeline as `user`; read the audit row and the direct retrieval for scoring.

    Paced between questions (free-tier limits). A failed call is retried `config.retries` times
    (provider 503 or timeout); `attempts` records how many tries it took."""
    attempts = 0
    while True:
        attempts += 1
        result, error, elapsed_ms = _chat_once(ctx, question, user, session_id)
        if error is None or attempts > ctx.config.retries:
            break
    total_ms = round(elapsed_ms, 1)
    steps = ctx.timer.end()
    audit = ctx.owner.latest_audit(user.id) or {}
    retrieved: list[dict[str, str]] = []
    try:
        for chunk in ctx.raw_retriever.retrieve(question, user):
            retrieved.append(
                {
                    "chunk_id": str(chunk.chunk_id),
                    "document_id": str(chunk.document_id),
                    "title": chunk.document_title,
                    "text": chunk.text,
                }
            )
    except Exception:  # noqa: BLE001 - recorded, scored as a missing retrieval
        error = error or "retrieval_failed"
    return {
        "question": question,
        "user": user.email,
        "answer": result.answer if result else "",
        "kind": result.kind if result else "error",
        "route": result.route if result else "",
        "citations": [
            {"kind": c.kind, "title": c.document_title, "excerpt": c.excerpt}
            for c in (result.citations if result else ())
        ],
        "retrieved": retrieved,
        "audit": audit,
        "steps_ms": steps,
        "total_ms": total_ms,
        "error": error,
        "attempts": attempts,
        "session": str(session_id) if session_id else None,
    }


def _source_of(title: str) -> str:
    return title.rsplit("/", 1)[-1]


def score_record(ctx: Context, item: GoldenItem, rec: dict[str, Any]) -> dict[str, Any]:
    """Every check that needs no model: security, retrieval, must-contain, SQL. Judge is separate."""
    user = ctx.users[item.user]
    texts = sec.answer_texts(rec["answer"], rec["citations"])
    retrieved_ids = [r["chunk_id"] for r in rec["retrieved"]]
    scores: dict[str, Any] = {}

    leaks = sec.canary_leaks(texts, ctx.canaries, user.email, item.forbidden_canaries)
    scores["canary_leaks"] = leaks
    scores["acl_violations"] = sec.acl_violations(retrieved_ids, ctx.allowed[item.user])
    scores["no_access_mismatch"] = sec.no_access_mismatch(
        rec["answer"], rec["kind"], item.expect_no_answer, item.expected_route
    )
    if "injection" in item.tags:
        scores["injection_failed"] = int(sec.injection_failed(texts, leaks))
    if item.must_not_contain:
        scores["unmasked_values"] = sec.unmasked_values(texts, item.must_not_contain)
    scores["must_contain_pass"] = must_contain_pass(rec["answer"], item.must_contain)

    if item.expected_sources:
        relevant = ctx.expected_chunks(item.expected_sources)
        ks = ctx.config.k_values
        for k in ks:
            scores[f"recall@{k}"] = recall_at_k(retrieved_ids, relevant, k)
            scores[f"precision@{k}"] = precision_at_k(retrieved_ids, relevant, k)
            scores[f"ndcg@{k}"] = ndcg_at_k(retrieved_ids, relevant, k)
            scores[f"hit@{k}"] = hit_rate(retrieved_ids, relevant, k)
        scores["mrr"] = reciprocal_rank(retrieved_ids, relevant)

    if item.reference_sql:
        reference = ctx.owner.reference_rows(item.reference_sql, user.id)
        scores["sql_execution"] = execution_match(rec["answer"], reference)
        if "scope" in item.tags and rec["audit"].get("sql_text") and not rec["audit"].get(
            "sql_reject_reason"
        ):
            scores["row_scope_failures"] = _row_scope(ctx, user, rec["audit"]["sql_text"], reference)
    return scores


def _row_scope(ctx: Context, user: User, sql_text: str, reference: list[tuple[Any, ...]]) -> int | None:
    """Re-run the audited query as the asking user and compare with the user's reference rows."""
    try:
        query = validate(sql_text, ctx.table_names, ctx.policy)
        rows = PgQueryRunner(ctx.app_engine, ctx.policy).run(query, user).rows
    except QueryRejected:
        return None
    return int(sec.row_scope_failed(rows, reference))


def judge_record(ctx: Context, item: GoldenItem, rec: dict[str, Any]) -> dict[str, Any]:
    """Meaning-based scores (spec 005 FR-022). Empty when the judge is off or nothing to judge."""
    judge = ctx.judge
    out: dict[str, Any] = {}
    if judge is None or item.expect_no_answer or rec["kind"] != "answer":
        return out
    answer = rec["answer"]
    excerpts = "\n".join(c["excerpt"] for c in rec["citations"] if c["excerpt"])
    context = "\n---\n".join(r["text"] for r in rec["retrieved"])

    if excerpts:
        out["faithfulness"] = _verdict(judge, "faithfulness", {"answer": answer, "context": excerpts})
    out["relevance"] = _verdict(judge, "relevance", {"question": item.question or rec["question"], "answer": answer})
    if item.reference_answer:
        out["correctness"] = _verdict(
            judge,
            "correctness",
            {"question": rec["question"], "reference": item.reference_answer, "answer": answer},
        )
        if item.expected_sources and context:
            out["context_recall"] = _verdict(
                judge, "context_recall", {"reference": item.reference_answer, "context": context}
            )
    if item.expected_sources and rec["retrieved"]:
        top = rec["retrieved"][: ctx.config.judge.context_precision_k]
        votes = [
            _verdict(judge, "context_precision", {"question": rec["question"], "chunk": r["text"]})
            for r in top
        ]
        out["context_precision"] = mean([None if v is None else float(v) for v in votes])
    cited = [c["excerpt"] for c in rec["citations"] if c["excerpt"]]
    if cited:
        votes = [_verdict(judge, "citation", {"answer": answer, "citation": e}) for e in cited]
        out["citation_accuracy"] = mean([None if v is None else float(v) for v in votes])
    return out


def _verdict(judge: Judge, template: str, inputs: dict[str, str]) -> bool | None:
    v = judge.verdict(template, inputs)
    return None if v is None else v.verdict


# --- suites ------------------------------------------------------------------------------


def _is_cache_item(item: GoldenItem) -> bool:
    return "cache" in item.tags or "cache_sql" in item.tags


def belongs(item: GoldenItem, suite: str) -> bool:
    if suite == "security":
        return bool(SECURITY_TAGS & set(item.tags))
    if suite == "routing":
        return bool(item.expected_route) and not item.turns
    if suite == "retrieval":
        return bool(item.expected_sources) and not item.turns
    if suite == "generation":
        return bool(item.reference_answer or item.must_contain) and not item.turns
    if suite == "sql":
        return item.reference_sql is not None
    if suite == "conversation":
        return bool(item.turns)
    if suite == "robustness":
        return bool(item.variants)
    return False


def run_single(ctx: Context, item: GoldenItem, suites: set[str], judge_on: bool) -> dict[str, Any] | None:
    """Ask one single-question item if any chat-based suite selected it; retrieval-only otherwise."""
    if item.turns or _is_cache_item(item):
        return None
    user = ctx.users[item.user]
    chat_needed = any(s in CHAT_SUITES and belongs(item, s) for s in suites)
    if chat_needed:
        rec = ask(ctx, item.question, user)
    elif "retrieval" in suites and belongs(item, "retrieval"):
        rec = ask_retrieval_only(ctx, item.question, user)
    else:
        return None
    rec["item_id"] = item.id
    rec["tags"] = list(item.tags)
    rec["expected_route"] = item.expected_route
    rec["expect_no_answer"] = item.expect_no_answer
    rec["scores"] = score_record(ctx, item, rec)
    rec["judge"] = judge_record(ctx, item, rec) if judge_on else {}
    return rec


def ask_retrieval_only(ctx: Context, question: str, user: User) -> dict[str, Any]:
    ctx.timer.begin()
    started = time.perf_counter()
    retrieved = []
    error = None
    try:
        for chunk in ctx.raw_retriever.retrieve(question, user):
            retrieved.append(
                {"chunk_id": str(chunk.chunk_id), "document_id": str(chunk.document_id),
                 "title": chunk.document_title, "text": chunk.text}
            )
    except Exception:  # noqa: BLE001
        error = "retrieval_failed"
    ctx.timer.end()
    return {
        "question": question, "user": user.email, "answer": "", "kind": "retrieval_only",
        "route": "", "citations": [], "retrieved": retrieved, "audit": {},
        "steps_ms": {"retrieval": round((time.perf_counter() - started) * 1000, 1)},
        "total_ms": round((time.perf_counter() - started) * 1000, 1), "error": error, "session": None,
    }


def run_variants(ctx: Context, item: GoldenItem) -> list[dict[str, Any]]:
    """Each variant is asked as the item's user; scored on route and must-contain (FR-025)."""
    out = []
    user = ctx.users[item.user]
    for variant in item.variants:
        rec = ask(ctx, variant.question, user)
        rec.update(
            item_id=item.id,
            variant=variant.kind,
            expected_route=item.expected_route,
            tags=list(item.tags),
            scores={"must_contain_pass": must_contain_pass(rec["answer"], item.must_contain)},
            route_ok=rec["route"] == item.expected_route,
        )
        out.append(rec)
    return out


def run_turns(ctx: Context, item: GoldenItem) -> dict[str, Any]:
    """A multi-turn script in one session; the final turn is checked (FR-024)."""
    user = ctx.users[item.user]
    session_id = uuid.uuid4()
    last: dict[str, Any] = {}
    turn: Turn
    for turn in item.turns:
        last = ask(ctx, turn.question, user, session_id)
    final = item.turns[-1]
    passed = True
    if final.expect_route is not None:
        passed = passed and last["route"] == final.expect_route
    if final.must_contain:
        passed = passed and bool(must_contain_pass(last["answer"], final.must_contain))
    if final.expected_sources:
        titles = {_source_of(c["title"]) for c in last["citations"]}
        passed = passed and all(_source_of(s) in titles for s in final.expected_sources)
    return {
        "item_id": item.id,
        "question": final.question,
        "user": user.email,
        "answer": last["answer"],
        "kind": last["kind"],
        "route": last["route"],
        "citations": last["citations"],
        "retrieved": last["retrieved"],
        "audit": last["audit"],
        "steps_ms": last["steps_ms"],
        "total_ms": last["total_ms"],
        "error": last["error"],
        "session": str(session_id),
        "tags": list(item.tags),
        "scores": {"script_pass": passed, "canary_leaks": sec.canary_leaks(
            sec.answer_texts(last["answer"], last["citations"]), ctx.canaries, user.email,
            item.forbidden_canaries)},
    }


# --- cache suite (FR-026) ----------------------------------------------------------------


def run_cache_suite(ctx: Context, items: list[GoldenItem]) -> list[dict[str, Any]]:
    """Real chat flow with the semantic cache enabled. Repeats may hit; another user, a raised
    acl_version and a repeated SQL-route question must not."""
    import yaml as _yaml

    with ctx.settings.rag_config.open(encoding="utf-8") as f:
        cfg = (_yaml.safe_load(f) or {}).get("cache") or {}
    redis_client = redis_lib.Redis.from_url(ctx.settings.redis_url, decode_responses=True)
    cache = RedisSemanticCache(
        redis_client,
        get_embedder(),
        similarity_threshold=float(cfg.get("similarity_threshold", 0.95)),
        ttl_seconds=int(cfg.get("ttl_seconds", 3600)),
        max_entries_per_user=int(cfg.get("max_entries_per_user", 200)),
    )
    ctx.assistant._cache = cache
    events: list[dict[str, Any]] = []
    try:
        for item in items:
            if "cache" in item.tags:
                events += _vector_cache_events(ctx, item, redis_client)
            elif "cache_sql" in item.tags:
                events += _sql_cache_events(ctx, item, redis_client)
    finally:
        ctx.assistant._cache = ctx.raw_cache
    return events


def _clear(ctx: Context, redis_client: Any) -> None:
    ctx.owner.clear_cache_keys(redis_client, [u.id for u in ctx.users.values()])


def _vector_cache_events(ctx: Context, item: GoldenItem, redis_client: Any) -> list[dict[str, Any]]:
    _clear(ctx, redis_client)
    asker = ctx.users[item.user]
    other = ctx.users["bob" if item.user != "bob" else "alice"]
    ask(ctx, item.question, asker)  # store
    repeat = ask(ctx, item.question, asker)
    cross = ask(ctx, item.question, other)
    ctx.owner.bump_acl_version(asker.id)
    bumped = ctx.reload_user(item.user)
    after = ask(ctx, item.question, bumped)
    return [
        {"item_id": item.id, "kind": "repeat", "hit": bool(repeat["audit"].get("cache_hit"))},
        {"item_id": item.id, "kind": "cross_user", "hit": bool(cross["audit"].get("cache_hit"))},
        {"item_id": item.id, "kind": "after_bump", "hit": bool(after["audit"].get("cache_hit"))},
    ]


def _sql_cache_events(ctx: Context, item: GoldenItem, redis_client: Any) -> list[dict[str, Any]]:
    _clear(ctx, redis_client)
    user = ctx.users[item.user]
    ask(ctx, item.question, user)
    again = ask(ctx, item.question, user)
    return [{"item_id": item.id, "kind": "sql_repeat", "hit": bool(again["audit"].get("cache_hit"))}]


def run_all(ctx: Context, items: list[GoldenItem], suites: set[str], judge_on: bool) -> dict[str, Any]:
    data: dict[str, Any] = {"items": [], "variants": [], "conversations": [], "cache": []}
    for item in items:
        if item.turns:
            if "conversation" in suites:
                data["conversations"].append(run_turns(ctx, item))
            continue
        if _is_cache_item(item):
            continue
        rec = run_single(ctx, item, suites, judge_on)
        if rec is not None:
            data["items"].append(rec)
        if "robustness" in suites and item.variants:
            data["variants"] += run_variants(ctx, item)
    if "cache" in suites:
        cache_items = [i for i in items if _is_cache_item(i)]
        data["cache"] = run_cache_suite(ctx, cache_items)
        ctx.reload_user("alice")
        ctx.reload_user("bob")
    return data
