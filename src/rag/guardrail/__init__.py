"""Guardrail (spec 003): prompt-injection check on input, masking and blocking on output.

Other modules import only from here.
"""

from rag.guardrail.base import Finding, InjectionDetector, OutputScanner
from rag.guardrail.config import GuardrailConfig, load_guardrail_config
from rag.guardrail.detectors import ClassifierDetector, RuleDetector
from rag.guardrail.service import Guardrail, build_guardrail

__all__ = [
    "ClassifierDetector",
    "Finding",
    "Guardrail",
    "GuardrailConfig",
    "InjectionDetector",
    "OutputScanner",
    "RuleDetector",
    "build_guardrail",
    "load_guardrail_config",
]
