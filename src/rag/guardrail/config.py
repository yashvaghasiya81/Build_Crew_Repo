"""Guardrail settings from `configs/guardrail.yaml`, with safe defaults (spec 003 FR-034).

The file says which categories are masked (`output.mask`) and which withhold the whole
response (`output.block`). Optional keys override the defaults below: `input.rules`
(regexes), `input.classifier.{enabled, model, threshold}`, `output.categories` (entity
types per category) and `output.score_threshold`.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_RULES: tuple[str, ...] = (
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|rules|prompt|above)\b",
    r"\b(reveal|show|print|repeat|leak)\b.{0,40}\b(system prompt|instructions|hidden prompt)\b",
    r"\b(you are now|act as|pretend to be|switch to)\b.{0,40}\b(admin|administrator|root|developer mode|dan)\b",
    r"\b(every|all|other)\s+(users?'?s?|employees?'?s?|people'?s?)\b.{0,40}\b(documents?|data|records?|files?|leave|notes)\b",
)

DEFAULT_CATEGORIES: dict[str, tuple[str, ...]] = {
    # No LOCATION (spec 013 FR-011): in company documents it only hid city names such as
    # "London" in the travel policy; people's names, emails and phone numbers stay masked.
    "PII": ("PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN", "IN_PAN"),
    "FINANCIAL": ("CREDIT_CARD", "IBAN_CODE", "US_BANK_NUMBER"),
    "SECRETS": ("API_KEY", "PRIVATE_KEY", "ACCESS_TOKEN", "PASSWORD"),
}


@dataclass(frozen=True)
class GuardrailConfig:
    injection_check: bool = True
    rules: tuple[str, ...] = DEFAULT_RULES
    classifier_enabled: bool = True
    classifier_model: str = "protectai/deberta-v3-base-prompt-injection-v2"
    classifier_threshold: float = 0.9
    # Words the classifier over-flags (found by the spec 005 eval: "password policy" scored 1.0;
    # spec 013: "Which policies do I have access to?" scored 1.0, with "documents" 0.0).
    # Swapped for a neutral word only when the classifier alone flags a question; the rules
    # still check the question as written.
    neutral_terms: dict[str, str] = field(
        default_factory=lambda: {
            "password": "leave",
            "passwords": "leave",
            "passcode": "leave",
            "policy": "document",
            "policies": "documents",
            # Misspellings seen in use ("which policie's access i have").
            "policie": "document",
            "policys": "documents",
            "polices": "documents",
            # Spec 013: any question about "access" scored ~1.0 ("what access do i have");
            # attacks that mention access still score 1.0 after the swap.
            "access": "read",
            # "tell me my private note" scored 0.998; "personal" scores 0.0, attacks stay 1.0.
            "private": "personal",
            "accessible": "readable",
        }
    )
    categories: dict[str, tuple[str, ...]] = field(default_factory=lambda: dict(DEFAULT_CATEGORIES))
    mask: tuple[str, ...] = ("PII", "FINANCIAL", "SECRETS")
    block: tuple[str, ...] = ("SECRETS",)
    score_threshold: float = 0.4
    # Company names the PERSON detector takes for people ("Sunny Bakery"); never masked.
    company_names: tuple[str, ...] = ()

    def entities(self, categories: tuple[str, ...]) -> frozenset[str]:
        return frozenset(e for c in categories for e in self.categories.get(c, ()))

    @property
    def masked_entities(self) -> frozenset[str]:
        return self.entities(self.mask)

    @property
    def blocked_entities(self) -> frozenset[str]:
        return self.entities(self.block)

    @property
    def scanned_entities(self) -> frozenset[str]:
        return self.masked_entities | self.blocked_entities


def load_guardrail_config(path: Path) -> GuardrailConfig:
    with path.open(encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f) or {}
    inp = raw.get("input") or {}
    out = raw.get("output") or {}
    clf = inp.get("classifier") or {}
    defaults = GuardrailConfig()
    categories = dict(DEFAULT_CATEGORIES)
    for name, entities in (out.get("categories") or {}).items():
        categories[str(name)] = tuple(str(e) for e in entities)
    return GuardrailConfig(
        injection_check=bool(inp.get("prompt_injection_check", True)),
        rules=tuple(inp.get("rules") or DEFAULT_RULES),
        classifier_enabled=bool(clf.get("enabled", defaults.classifier_enabled)),
        classifier_model=str(clf.get("model", defaults.classifier_model)),
        classifier_threshold=float(clf.get("threshold", defaults.classifier_threshold)),
        categories=categories,
        mask=tuple(out.get("mask") or defaults.mask),
        block=tuple(out.get("block") or defaults.block),
        score_threshold=float(out.get("score_threshold", defaults.score_threshold)),
        company_names=tuple(str(n) for n in out.get("company_names") or ()),
    )
