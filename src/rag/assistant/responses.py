"""The fixed texts of the chat assistant.

Every outcome that must not reveal *why* it happened uses one constant here, so for
example "no document matches" and "the matching document is not visible to you" give the
same bytes (spec 003 FR-029, spec 004 FR-055), and internal errors name no step (FR-006).
"""

# One text for both routes (spec 004 FR-057): it names neither documents nor data tables,
# so "no access" and "no data" look the same whichever route ran.
COULDNT_FIND = "I couldn't find an answer to that in the information available to you."
REFUSED = "I can't help with that request."
WITHHELD = "I can't share that answer because it contains sensitive information."
DEFAULT_FOLLOW_UP = "Could you say a bit more about what you are looking for?"
GENERIC_ERROR = "Something went wrong. Please try again later."
INVALID_QUESTION = "Invalid question"
MODELS_BUSY = "Many people are asking right now. Please try again in a minute."
RATE_LIMITED = "Too many questions. Please wait a minute and try again."

# Spec 013: the answer to "which documents can I access?".
CATALOG_INTRO = "You can ask me about these {count} documents:"
NO_DOCUMENTS = "You don't have access to any documents yet."
