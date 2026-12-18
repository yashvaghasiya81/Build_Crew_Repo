"""Routing (spec 003): classify a question as vector, sql, both or unclear.

Other modules import only from here.
"""

from rag.routing.service import (
    INTENT_INSTRUCTION,
    INTENT_TASK,
    IntentRouter,
    IntentSchema,
    build_intent_user_content,
    load_confidence_threshold,
)

__all__ = [
    "INTENT_INSTRUCTION",
    "INTENT_TASK",
    "IntentRouter",
    "IntentSchema",
    "build_intent_user_content",
    "load_confidence_threshold",
]
