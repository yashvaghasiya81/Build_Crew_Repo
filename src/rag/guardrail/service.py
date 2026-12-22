"""Entry point of guardrail/: `Guardrail.check_input(question)` and
`Guardrail.check_output(texts, requester)` (spec 003 FR-008, FR-009, FR-031 – FR-036).

Input: every detector runs; any one flagging refuses the question.
Output: each text is scanned for the configured categories. A blocked category (secrets)
anywhere withholds the whole response; masked categories are replaced by `<ENTITY_TYPE>`.
The requester's own name (from their email's local part, since users have no name field)
is not masked; their other PII is. Any exception propagates, so the assistant answers
with the generic error and returns no text (fail closed, FR-036).
"""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from rag.access import User
from rag.guardrail.base import Finding, InjectionDetector, OutputScanner
from rag.guardrail.config import GuardrailConfig, load_guardrail_config
from rag.guardrail.detectors import ClassifierDetector, RuleDetector
from rag.shared import InputVerdict, OutputVerdict

_NAME_SPLIT = re.compile(r"[^a-z]+")

# Spec 004 FR-037: "has Alice taken", "Alice's leave", "my manager's leave", "everyone".
_OTHER_PEOPLE = re.compile(
    r"\b(every(one|body)|(all|other|another|which|any) (employees?|users?|people|persons?|staff"
    r"|colleagues?|members?)|my (manager|boss|team|colleagues?|co-?workers?|teammates?))\b",
    re.IGNORECASE,
)
_ASKED_SUBJECT = re.compile(
    r"\b(?:has|have|had|did|does|do|can|is|was|will)\s+(?P<who>[a-z]+)\s+"
    r"(?:taken?|took|used?|have|had|got|left|exceed(?:ed)?|on leave|sick|still)\b",
    re.IGNORECASE,
)
_POSSESSIVE = re.compile(r"\b(?P<who>[a-z]+)['\u2019]s\b", re.IGNORECASE)
_WORK_WORDS = frozenset(
    {
        *("leave", "leaves", "balance", "record", "records", "holiday", "holidays", "vacation"),
        *("annual", "sick", "casual", "earned", "unpaid", "paid", "maternity", "paternity"),
        *("policy", "days", "hr", "wfh", "diwali", "holi", "christmas", "eid", "hi", "hello"),
    }
)
_NOT_A_PERSON = frozenset(
    {
        "i", "we", "you", "it", "that", "this", "there",
        "what", "who", "how", "when", "where", "been", "days",
        "day", "leave", "leaves", "the", "my", "our", "year",
        "month", "week", "today", "yesterday", "tomorrow", "company", "employee",
        "policy", "ever", "already", "not", "january", "february", "march",
        "april", "may", "june", "july", "august", "september", "october",
        "november", "december",
    }
)


class Guardrail:
    def __init__(
        self,
        detectors: Sequence[InjectionDetector],
        scanner: OutputScanner,
        config: GuardrailConfig,
    ) -> None:
        self._detectors = list(detectors)
        self._scanner = scanner
        self._config = config

    def warm(self) -> None:
        """Load the classifier now, so the first questions don't each load it (spec 021 FR-010)."""
        for detector in self._detectors:
            if isinstance(detector, ClassifierDetector):
                detector.warm()

    # --- input -------------------------------------------------------------------------

    def check_input(self, question: str) -> InputVerdict:
        if not self._config.injection_check:
            return InputVerdict(allowed=True, actions={"injection": False})
        # Rules refuse on the question as written.
        if any(isinstance(d, RuleDetector) and d.is_injection(question) for d in self._detectors):
            return InputVerdict(allowed=False, actions={"injection": True})
        # The classifier alone flagged it. It can fire on a business word (e.g. "password"), so
        # re-score with those words neutralised: refuse only if it still flags the question.
        classifiers = [d for d in self._detectors if isinstance(d, ClassifierDetector)]
        flagged = any(d.is_injection(question) for d in classifiers)
        if flagged:
            neutral = _neutralise(question, self._config.neutral_terms)
            flagged = any(d.is_injection(neutral) for d in classifiers)
        return InputVerdict(allowed=not flagged, actions={"injection": flagged})

    def names_other_person(self, question: str, requester: User) -> bool:
        """True if the question asks about someone else's records (spec 004 FR-037). The data
        route only ever returns the asking user's own rows, and an answer model would present
        them as that person's. Same result whether or not such a colleague exists."""
        if _OTHER_PEOPLE.search(question):
            return True
        own = _name_tokens(requester.email)
        for pattern in (_ASKED_SUBJECT, _POSSESSIVE):
            for m in pattern.finditer(question):
                word = m.group("who").lower()
                if word not in _NOT_A_PERSON and word not in own:
                    return True
        return any(
            (name := _without_work_words(question[f.start : f.end]))
            and not _is_own_name(name, own)
            and not _in_company_name(question, f, self._config.company_names)
            for f in self._scanner.scan(question, frozenset({"PERSON"}))
        )

    # --- output ------------------------------------------------------------------------

    def check_output(self, texts: Mapping[str, str], requester: User) -> OutputVerdict:
        own_name = _name_tokens(requester.email)
        masked: dict[str, str] = {}
        counts: dict[str, int] = {}
        blocked: set[str] = set()
        for key, text in texts.items():
            findings = [
                f
                for f in self._scanner.scan(text, self._config.scanned_entities)
                if not (
                    f.entity_type == "PERSON"
                    and (
                        _is_own_name(text[f.start : f.end], own_name)
                        or _in_company_name(text, f, self._config.company_names)
                    )
                )
            ]
            for f in findings:
                counts[f.entity_type] = counts.get(f.entity_type, 0) + 1
                if f.entity_type in self._config.blocked_entities:
                    blocked.add(f.entity_type)
            masked[key] = _mask(
                text, [f for f in findings if f.entity_type in self._config.masked_entities]
            )
        # Counts and entity types only: never the matched text.
        actions = {"masked": dict(sorted(counts.items())), "blocked": sorted(blocked)}
        if blocked:
            return OutputVerdict(texts=None, withheld=True, actions=actions)
        return OutputVerdict(texts=masked, withheld=False, actions=actions)


def _neutralise(text: str, terms: Mapping[str, str]) -> str:
    """Swap business words that trip the classifier for neutral ones, for the re-check only."""
    for word, neutral in terms.items():
        text = re.sub(rf"\b{re.escape(word)}\b", neutral, text, flags=re.IGNORECASE)
    return text


def _name_tokens(email: str) -> frozenset[str]:
    local = email.split("@", 1)[0].lower()
    return frozenset(t for t in _NAME_SPLIT.split(local) if len(t) >= 2)


def _is_own_name(span: str, own: frozenset[str]) -> bool:
    words = [w for w in _NAME_SPLIT.split(span.lower()) if w]
    return bool(words) and all(w in own for w in words)


def _without_work_words(span: str) -> str:
    """The detector also takes "Casual Leave" or a reference such as "f06e-0" for a person.
    Only those words go: what is left of "Alice Annual Leave" is still a name."""
    return " ".join(
        w
        for w in span.split()
        if w.lower() not in _WORK_WORDS and not any(c.isdigit() for c in w)
    )


def _in_company_name(text: str, finding: Finding, names: Sequence[str]) -> bool:
    """True if the finding lies wholly inside a full company name as written in the text, so
    "Sunny Bakery" stays while a person called "Sunny" is still masked."""
    return any(
        m.start() <= finding.start and finding.end <= m.end()
        for name in names
        for m in re.finditer(rf"\b{re.escape(name)}\b", text)
    )


def _mask(text: str, findings: Sequence[Finding]) -> str:
    """Replace each finding with `<ENTITY_TYPE>`. Where spans overlap, the higher-scoring
    one wins (an email beats a looser PERSON guess around it). Applied right to left."""
    kept: list[Finding] = []
    for f in sorted(findings, key=lambda f: (-f.score, -(f.end - f.start))):
        if all(f.end <= k.start or f.start >= k.end for k in kept):
            kept.append(f)
    for f in sorted(kept, key=lambda f: f.start, reverse=True):
        text = f"{text[: f.start]}<{f.entity_type}>{text[f.end :]}"
    return text


def build_guardrail(config_path: Path) -> Guardrail:
    """The production guardrail: rule + local classifier detectors, Presidio scanner."""
    from rag.guardrail.presidio_scanner import PresidioScanner

    config = load_guardrail_config(config_path)
    detectors: list[InjectionDetector] = [RuleDetector(config.rules)]
    if config.classifier_enabled:
        detectors.append(ClassifierDetector(config.classifier_model, config.classifier_threshold))
    return Guardrail(detectors, PresidioScanner(config.score_threshold), config)
