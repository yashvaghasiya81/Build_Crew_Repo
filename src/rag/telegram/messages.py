"""The bot's own fixed texts (spec 006). None of them depends on data, so none can leak a
hint about accounts, codes or documents. Answers from `/chat` are never rewritten here."""

LINK_FIRST = "Please connect your account first: open the Connect Telegram link from the web app."
COULD_NOT_LINK = "That code did not work. Create a new link code on the web app and try again."


def linked(hours: int) -> str:
    """The reply after a successful link. Only the configured link lifetime goes into it."""
    unit = "hour" if hours == 1 else "hours"
    return f"Your chat is linked for {hours} {unit}. Ask me a question."


NEW_SESSION = "Started a new conversation. Ask me a question."
TEXT_ONLY = "I can only answer text questions."
INVALID_QUESTION = "I could not read that question. Please rephrase it and try again."
UNAVAILABLE = "Something went wrong while answering. Please try again in a moment."
