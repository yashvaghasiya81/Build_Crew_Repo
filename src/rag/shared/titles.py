"""Readable document names for people (spec 013 FR-006).

`onboarding-faq.md` -> "Onboarding FAQ", `03-travel-policy.docx` -> "Travel Policy". Used where a
person reads a document's name (the document list, the answer model's source titles, Telegram's
source line). The stored title and the API's `document_title` stay the file name.
"""

import re

_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_ORDER_PREFIX = re.compile(r"^\d+[\s._-]+")
_ACRONYMS = {"faq", "hr", "it", "vpn", "pto", "kpi", "sop", "nda", "id"}
_SMALL_WORDS = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to"}
PRIVATE_NOTE_NAME = "Personal notes"


def is_private_note(source: str, source_id: str) -> bool:
    return source == "local" and source_id.lower().startswith("private/")


def readable_title(title: str, source: str = "", source_id: str = "") -> str:
    """The name a person sees for a document. A private note is "Personal notes"."""
    if is_private_note(source, source_id):
        return PRIVATE_NOTE_NAME
    stem = _ORDER_PREFIX.sub("", _EXTENSION.sub("", title.strip()))
    words = [w for w in re.split(r"[\s_-]+", stem) if w]
    if not words:
        return title
    named = []
    for i, word in enumerate(words):
        low = word.lower()
        if low in _ACRONYMS:
            named.append(low.upper())
        elif i > 0 and low in _SMALL_WORDS:
            named.append(low)
        elif word.isupper() or any(c.isdigit() for c in word):
            named.append(word)
        else:
            named.append(word[:1].upper() + word[1:])
    return " ".join(named)
