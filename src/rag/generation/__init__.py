"""Generation (spec 003): write a cited answer from retrieved chunks (and, spec 004, the
user's rows). Other modules import only from here."""

from rag.generation.prompt import (
    ANSWER_INSTRUCTION,
    OVERVIEW_INSTRUCTION,
    AnswerSchema,
    build_answer_user_content,
)
from rag.generation.service import ANSWER_TASK, AnswerWriter

__all__ = [
    "ANSWER_INSTRUCTION",
    "ANSWER_TASK",
    "OVERVIEW_INSTRUCTION",
    "AnswerSchema",
    "AnswerWriter",
    "build_answer_user_content",
]
