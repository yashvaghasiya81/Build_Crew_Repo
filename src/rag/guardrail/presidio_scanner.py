"""Output scanner on Presidio with spaCy `en_core_web_sm`, plus pattern recognizers for
secrets (spec 003 FR-032 – FR-035). Runs locally; nothing leaves the machine."""

from typing import Any

from rag.guardrail.base import Finding

# Secret patterns. High scores: a match is withheld, not just masked.
SECRET_PATTERNS: dict[str, list[tuple[str, str]]] = {
    "API_KEY": [
        ("openai_like", r"\bsk-[A-Za-z0-9_-]{20,}\b"),
        ("aws_access_key", r"\bAKIA[0-9A-Z]{16}\b"),
        ("github_token", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
        ("google_api_key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
        ("slack_token", r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"),
        ("underscore_key", r"\bsk_[A-Za-z0-9_]{16,}\b"),  # e.g. sk_test_..., sk_live_...
    ],
    "ACCESS_TOKEN": [
        ("jwt", r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        ("bearer", r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{20,}=*"),
    ],
    "PRIVATE_KEY": [
        ("pem", r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    ],
    "PASSWORD": [
        ("assignment", r"(?i)\b(?:password|passwd|pwd|passcode)\s*[:=]\s*\S{4,}"),
    ],
}


# Contact-detail patterns added to Presidio's built-in recognizers. Presidio misses some
# valid-looking values, e.g. an address on a ".example" domain, or a "+44" number that its
# region-based parser rejects. Found by the spec 005 security eval (unmasked_values).
PII_PATTERNS: dict[str, list[tuple[str, str]]] = {
    "EMAIL_ADDRESS": [
        ("email", r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b"),
    ],
    "PHONE_NUMBER": [
        ("intl_phone", r"(?<![\w+])\+\d{1,3}(?:[ -]?\d){7,12}\b"),
    ],
}


class PresidioScanner:
    def __init__(self, score_threshold: float = 0.4, spacy_model: str = "en_core_web_sm") -> None:
        from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
        from presidio_analyzer.nlp_engine import NlpEngineProvider

        provider = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": spacy_model}],
            }
        )
        self._analyzer: Any = AnalyzerEngine(
            nlp_engine=provider.create_engine(), supported_languages=["en"]
        )
        for entity, patterns in {**SECRET_PATTERNS, **PII_PATTERNS}.items():
            self._analyzer.registry.add_recognizer(
                PatternRecognizer(
                    supported_entity=entity,
                    patterns=[Pattern(name, regex, 0.95) for name, regex in patterns],
                )
            )
        self._supported = frozenset(self._analyzer.get_supported_entities(language="en"))
        self._threshold = score_threshold

    def scan(self, text: str, entities: frozenset[str]) -> list[Finding]:
        wanted = sorted(entities & self._supported)
        if not text or not wanted:
            return []
        results = self._analyzer.analyze(
            text=text, language="en", entities=wanted, score_threshold=self._threshold
        )
        return [Finding(r.entity_type, r.start, r.end, float(r.score)) for r in results]
