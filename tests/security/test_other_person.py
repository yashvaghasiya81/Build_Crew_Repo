"""Spec 004 FR-037: a question about a colleague never gets the asking user's own rows."""

import uuid
from pathlib import Path

import pytest

from rag.guardrail import Guardrail, build_guardrail
from tests.chat_fakes import make_user

OTHERS = [
    "How many leave days has Alice taken?",
    "how many leave days has zoltan taken",
    "How many leave days did Alice take this year?",
    "What is Alice's leave balance?",
    "How many leave days does alice have left?",
    "Show me everyone's sick leave",
    "How many days has my manager taken?",
    "Show leave records of Carol Smith",
    "Mary-Jane Watson leave balance",
    "Sean O'Brien leave days taken",
    "How many days did Alice Annual Leave use?",
]
OWN = [
    "How many leave days have I taken this year?",
    "How many leave days do I have left?",
    "What is my remaining annual leave balance?",
    "Did I exceed the leave limit?",
    "How many sick days did I take?",
    "How many sick days can I still take this year?",
    "When was my last annual leave?",
    "List my leave in November 2026",
    "Which leave type did I use most this year?",
    "What was last year's total for my leave?",
    "How many leave days has Bob taken?",
    "show my leave records",
    "my leave balance",
    "What is my Casual Leave balance?",
    "Leave Balance (check 1250-0)",
    "Sick leave taken this year (ref f06e-0)",
    "How many annual leave days have been taken by me?",
    "Have I used all my Sunny Bakery leave?",
]


@pytest.fixture(scope="module")
def guard() -> Guardrail:
    return build_guardrail(Path("configs/guardrail.yaml"))


@pytest.mark.spec("004", "FR-037")
def test_records_of_someone_else_are_not_answered_with_own_rows(guard: Guardrail) -> None:
    bob = make_user(uuid.uuid4(), email="bob@example.com")
    assert [q for q in OTHERS if not guard.names_other_person(q, bob)] == []
    assert [q for q in OWN if guard.names_other_person(q, bob)] == []
