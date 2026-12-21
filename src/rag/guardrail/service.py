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
                if not (f.entity_type == "PERSON" and _is_own_name(text[f.start : f.end], own_name))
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
