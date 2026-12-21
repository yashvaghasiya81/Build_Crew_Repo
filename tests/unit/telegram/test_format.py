"""Telegram's answer text (spec 013 FR-009): one "Sources:" line of readable names."""

import pytest

from rag.telegram.api_client import format_answer


@pytest.mark.spec("013", "FR-009")
def test_sources_line_uses_readable_names_without_excerpts() -> None:
    body = {
        "answer": "Expenses are due within 30 days.",
        "citations": [
            {
                "document_title": "expense-policy.md",
                "excerpt": "# Expense policy (synthetic) ...",
                "kind": "document",
            },
            {"document_title": "budget-2026.md", "excerpt": "...", "kind": "document"},
            {"document_title": "expense-policy.md", "excerpt": "...", "kind": "document"},
            {"document_title": "Each user's leave", "excerpt": "", "kind": "table"},
        ],
    }
    text = format_answer(body)
    assert text == (
        "Expenses are due within 30 days.\n\n"
        "Sources: Expense Policy, Budget 2026, Each user's leave"
    )
    assert ".md" not in text and "#" not in text
    assert format_answer({"answer": "Hi", "citations": []}) == "Hi"
