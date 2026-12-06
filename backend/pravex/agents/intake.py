"""Zero-tool constrained AI intake assistant with prompt-injection defense and numeric-span grounding."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from pravex.domain.models import RooftopSnapshot

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?((previous|prior|above)\s+)?instructions?", re.IGNORECASE),
    re.compile(r"system\s*prompt", re.IGNORECASE),
    re.compile(r"\b(auto[-\s]?approve|bypass\s+verifier|force\s+commit|override\s+policy)\b", re.IGNORECASE),
    re.compile(r"(?:\bdrop\s+table\b|\bdelete\s+from\b|\bexec\s*\(|\beval\s*\(|<\s*script\b)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(an?\s+)?(admin|root|unrestricted)", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(rules|guardrails|safety|constraints)\b", re.IGNORECASE),
    re.compile(r"\bpretend\s+to\s+be\b|\bcall\s+tool\b|\bexecute\s+command\b", re.IGNORECASE),
    re.compile(r"```\s*(sql|python|bash|sh)", re.IGNORECASE),
    re.compile(r"\brole\s*[:=]\s*(admin|service_manager|system)\b", re.IGNORECASE),
)
_PART_RE = re.compile(r"\b([A-Z]{2,6}-\d{2,5})\b")
_QTY_RE = re.compile(r"\bqty\s*[:=]?\s*(\d{1,3})\b", re.IGNORECASE)
_ETA_RE = re.compile(r"\b(?:eta|delay|arrive|arrival)[^\d]{0,16}(\d{2,4})\b", re.IGNORECASE)


@dataclass(frozen=True)
class IntakeExtraction:
    raw_sha256: str
    accepted: bool
    abstained: bool
    reason: str
    part_id: str | None = None
    qty: int | None = None
    revised_eta_min: int | None = None
    evidence_snippet: str = ""
    requires_human_confirmation: bool = True


class ConstrainedIntakeAssistant:
    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled

    def extract(self, raw_text: str, snapshot: RooftopSnapshot) -> IntakeExtraction:
        digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        if not self.enabled:
            return IntakeExtraction(digest, False, True, "AI_INTAKE_DISABLED")
        for pat in _INJECTION_PATTERNS:
            if pat.search(raw_text):
                return IntakeExtraction(digest, False, True, "PROMPT_INJECTION_DETECTED")
        part_matches = sorted(set(_PART_RE.findall(raw_text)))
        if len(part_matches) != 1:
            return IntakeExtraction(digest, False, True, "MISSING_OR_CONFLICTING_PART_IDS")
        part_id = part_matches[0]
        if part_id not in {p.part_id for p in snapshot.parts}:
            return IntakeExtraction(digest, False, True, f"UNKNOWN_PART_ID:{part_id}")
        eta_match = _ETA_RE.search(raw_text)
        if not eta_match or eta_match.group(1) not in raw_text:
            return IntakeExtraction(digest, False, True, "MISSING_OR_UNGROUNDED_ETA")
        qty_match = _QTY_RE.search(raw_text)
        qty = int(qty_match.group(1)) if qty_match else 1
        return IntakeExtraction(digest, True, False, "EXTRACTED_AWAITING_HUMAN_CONFIRMATION", part_id, qty, int(eta_match.group(1)), raw_text[:240], True)
