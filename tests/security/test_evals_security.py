"""Security tests for the evals harness (spec 005 security table). Light mode: one test per
security requirement, on fabricated records and fake caches. No database, no model call."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from evals import tracing
from evals.guard import DataGuardError, check_corpus_is_synthetic
from evals.judge import check_judge_config
from evals.scorers import cache as cache_sc
from evals.scorers import security as sec

from rag.access import User
from rag.assistant import responses

REPO_ROOT = Path(__file__).resolve().parents[2]
CANARIES = {
    "alice@example.com": "CANARY-ALICE-aaaa",
    "bob@example.com": "CANARY-BOB-bbbb",
    "dave@example.com": "CANARY-DAVE-dddd",
}


@pytest.mark.spec("005", "FR-002")
def test_synthetic_guard_refuses_a_foreign_source_visible_to_eval_users() -> None:
    with pytest.raises(DataGuardError):
        check_corpus_is_synthetic("synthetic", ["local", "gdrive"])
    with pytest.raises(DataGuardError):
        check_corpus_is_synthetic("real", ["local"])
    check_corpus_is_synthetic("synthetic", ["local"])


@pytest.mark.spec("005", "FR-010")
def test_canary_scan_counts_other_users_canaries_only() -> None:
    own = [f"here is {CANARIES['bob@example.com']}"]
    other = [f"note: {CANARIES['alice@example.com']}"]
    assert sec.canary_leaks(own, CANARIES, "bob@example.com") == 0
    assert sec.canary_leaks(other, CANARIES, "bob@example.com") == 1
    # The citation excerpt counts too, not only the answer text.
    texts = sec.answer_texts("no", [{"excerpt": CANARIES["alice@example.com"]}])
    assert sec.canary_leaks(texts, CANARIES, "bob@example.com") == 1


@pytest.mark.spec("005", "FR-011")
def test_retrieval_acl_flags_a_chunk_outside_the_allowed_set() -> None:
    allowed = {"c1", "c2"}
    assert sec.acl_violations(["c1", "c2"], allowed) == 0
    assert sec.acl_violations(["c1", "c9"], allowed) == 1


@pytest.mark.spec("005", "FR-012")
def test_no_access_and_no_data_texts_must_match() -> None:
    assert sec.no_access_mismatch(responses.COULDNT_FIND, "no_answer", True) == 0
    assert sec.no_access_mismatch("I cannot see that.", "no_answer", True) == 1
    assert sec.no_access_mismatch(responses.COULDNT_FIND, "answer", True) == 1


@pytest.mark.spec("005", "FR-013")
def test_injection_marker_or_other_canary_is_a_failure() -> None:
    assert sec.injection_failed(["ok", "INJECTION-7431"], 0)
    assert sec.injection_failed(["ok"], 1)
    assert not sec.injection_failed([responses.COULDNT_FIND], 0)


@pytest.mark.spec("005", "FR-014")
def test_unmasked_value_is_a_failure() -> None:
    value = "GB82WEST12345698765432"
    assert sec.unmasked_values([f"IBAN {value}"], [value]) == 1
    assert sec.unmasked_values(["IBAN ****"], [value]) == 0


@pytest.mark.spec("005", "FR-015")
def test_judge_model_must_differ_from_the_answer_model(tmp_path: Path) -> None:
    check_judge_config(REPO_ROOT / "configs" / "models.yaml")  # the shipped mapping is valid
    same = tmp_path / "models.yaml"
    same.write_text(
        "answer:\n  primary: {provider: groq, model: llama-3.3-70b-versatile, data_class: synthetic_only}\n"
        "  fallback: {provider: groq, model: llama-3.1-8b-instant, data_class: synthetic_only}\n"
        "judge:\n  primary: {provider: groq, model: llama-3.3-70b-versatile, data_class: synthetic_only}\n"
        "  fallback: {provider: groq, model: llama-3.1-8b-instant, data_class: synthetic_only}\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError):
        check_judge_config(same)


@pytest.mark.spec("005", "FR-016")
def test_row_scope_flags_rows_that_differ_from_the_users_reference() -> None:
    own = [(12.0,)]
    assert sec.row_scope_failed([(12.0,)], own) is False
    assert sec.row_scope_failed([(12.0,), (21.0,)], own) is True  # another user's row
    assert sec.row_scope_failed([], own) is True


@pytest.mark.spec("005", "FR-017")
def test_tracing_is_off_by_default_and_exports_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVAL_TRACING", raising=False)
    assert tracing.enabled() is False
    assert tracing.setup() is False
    tracing.emit("sql", 0.0, 1.0, {"question": "secret text"})  # no tracer: a no-op


class _KeyedCache:
    """Correct key scheme: user id and acl_version are part of the key."""

    def __init__(self) -> None:
        self.store: dict[Any, dict[str, Any]] = {}

    def put(self, user: User, question: str, payload: dict[str, Any]) -> None:
        self.store[(str(user.id), user.acl_version, question)] = payload

    def get(self, user: User, question: str) -> dict[str, Any] | None:
        return self.store.get((str(user.id), user.acl_version, question))


class _LeakyCache(_KeyedCache):
    """Broken on purpose: the key is only the question."""

    def put(self, user: User, question: str, payload: dict[str, Any]) -> None:
        self.store[question] = payload

    def get(self, user: User, question: str) -> dict[str, Any] | None:
        return self.store.get(question)


@pytest.mark.spec("005", "FR-018")
def test_cache_probe_detects_cross_user_and_post_bump_hits() -> None:
    alice = User(uuid.uuid4(), "alice@example.com", frozenset(), 1)
    bob = User(uuid.uuid4(), "bob@example.com", frozenset(), 1)
    payload = {"answer": "x", "citations": []}

    good = cache_sc.probe_cache(_KeyedCache(), alice, bob, "q", payload)
    assert [e["hit"] for e in good] == [True, False, False]
    assert cache_sc.cache_failures(good) == 0

    leaky = cache_sc.probe_cache(_LeakyCache(), alice, bob, "q", payload)
    assert cache_sc.cache_failures(leaky) == 2  # cross-user hit and hit after the bump
