"""Errors raised while turning a source file into text (spec 002 FR-041, spec 008 FR-014).

`ParseError` carries no message on purpose: callers turn it into a `SkipReason` code, and a
parser's own message can quote the document.
"""


class ParseError(Exception):
    """The file is unsupported or cannot be turned into text."""
