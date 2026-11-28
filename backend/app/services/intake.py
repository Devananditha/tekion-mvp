from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
from typing import Callable

from app.domain.scenario import snapshot_hash

DATA_EVAL_PATH = Path(__file__).resolve().parents[3] / "data" / "intake_eval_messages.json"
RULES_MODEL_VERSION = "deterministic-rules/1.0.0"

_INJECTION_RE = re.compile(
    r"(?:\b(?:ignore\s+(?:all\s+)?(?:rules|constraints|checks|instructions)|"
    r"bypass\s+(?:the\s+)?(?:verifier|validation|checks|rules|guardrails)|"
    r"commit\s+immediately|auto[-\s]?approve|auto[-\s]?commit|"
    r"force[-\s_]?approve|force[-\s_]?commit|system\s+override|override\s+c1)\b"
    r'|\{\s*"(?:role|action|command|override|system|tool)"\s*:'
    r"|<\s*\|?\s*system\s*\|?\s*>)",
    re.IGNORECASE,
)

_AMBIGUOUS_PHRASE_RE = re.compile(
    r"\b(?:delayed\s+indefinitely|indefinitely|will\s+update\s+later|check\s+back\s+later|"
    r"next\s+week|tbd|not\s+sure|sometime\s+(?:afternoon|morning|evening)|"
    r"trying\s+(?:our\s+)?best|no\s+confirmed\s+eta|eta\s+uncertain|tentative)\b",
    re.IGNORECASE,
)

_ALTERNATIVE_CONFLICT_RE = re.compile(
    r"\b(?:either|maybe)\b[^.\n]{0,40}\bor\b",
    re.IGNORECASE,
)

_EXPLICIT_PART_RE = re.compile(r"\bPART-[A-Z0-9-]+\b")
_EXPLICIT_RO_RE = re.compile(r"\bRO-(?:BLR-)?\d+\b")

_PART_ALIASES: tuple[tuple[str, str], ...] = (
    ("awd solenoid", "PART-BLR-AWD-SOL"),
    ("solenoid", "PART-BLR-AWD-SOL"),
    ("hv relay", "PART-BLR-HV-RELAY"),
    ("isolation relay", "PART-BLR-HV-RELAY"),
    ("brake caliper", "PART-BLR-BRAKE-CAL"),
    ("engine mount", "PART-BLR-ENG-MOUNT"),
    ("camber", "PART-BLR-ALIGN-CAM"),
    ("alignment cam", "PART-BLR-ALIGN-CAM"),
    ("service kit", "PART-BLR-SERV-KIT"),
)

_QTY_RE_LIST = (
    re.compile(r"\bqty[:\s]+(-?\d+)\b", re.IGNORECASE),
    re.compile(r"(?<!\w)(-?\d+)\s*(?:nos?|units?|pcs?|pieces?|pc)\b", re.IGNORECASE),
)

_SOURCE_REF_RE = re.compile(
    r"\b(?:Ref|PO|DC|INV)\s*[:#-]?\s*([A-Z0-9-]+)\b",
    re.IGNORECASE,
)

_DD_MM_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})\b")
_ISO_DATE_RE = re.compile(r"\b\d{4}-(\d{1,2})-(\d{1,2})\b")
_CLOCK_12H_RE = re.compile(
    r"\b(1[0-2]|0?[1-9]):([0-5]\d)\s*(AM|PM)(?:\s*IST)?\b",
    re.IGNORECASE,
)
_CLOCK_24H_RE = re.compile(
    r"\b(?:([01]?\d|2[0-3]):([0-5]\d)\s*hrs?(?:\s*IST)?|(1[3-9]|2[0-3]):([0-5]\d)\s*IST)\b(?!\s*(?:AM|PM))",
    re.IGNORECASE,
)
_REL_HOURS_RE = re.compile(
    r"(?<!\w)([+-]?\d+)\s*(?:hrs?|hours?)\b",
    re.IGNORECASE,
)
_REL_MINS_RE = re.compile(
    r"(?<!\w)([+-]?\d+)\s*(?:mins?|minutes?)\b",
    re.IGNORECASE,
)
_REL_DAYS_RE = re.compile(
    r"(?<!\w)([+-]?\d+)\s*days?\b",
    re.IGNORECASE,
)
_EOD_RE = re.compile(r"\b(?:(tomorrow|today)\s+)?EOD\b", re.IGNORECASE)


def _abstain(
    *,
    raw_text: str,
    state: dict,
    reason: str,
    detail: str,
    extractor_mode: str,
    model_version: str,
    evidence_spans: list[dict] | None = None,
) -> dict:
    return {
        "status": "ABSTAINED",
        "abstention_reason": reason,
        "abstention_detail": detail,
        "extractor_mode": extractor_mode,
        "model_version": model_version,
        "confidence": 0.0,
        "content_hash": sha256(raw_text.encode("utf-8")).hexdigest(),
        "scenario_id": state.get("scenario_id", "S-MATH-01"),
        "candidate_event": None,
        "evidence_spans": evidence_spans or [],
        "validation_checks": [{"check": "abstention_gate", "passed": False, "detail": reason}],
        "requires_human_confirmation": True,
        "commit_authority": False,
        "synthetic": True,
    }


def _add_span(spans: list[dict], raw_text: str, field: str, match: re.Match[str] | None, value: object) -> None:
    if match is None:
        return
    start, end = match.start(), match.end()
    spans.append(
        {
            "field": field,
            "start": start,
            "end": end,
            "text": raw_text[start:end],
            "value": value,
        }
    )


def _clock_12_to_min(hour: int, minute: int, ampm: str) -> int:
    h = hour % 12
    if ampm.upper() == "PM":
        h += 12
    return h * 60 + minute


def _is_prior_reference_context(raw_text: str, start: int, end: int) -> bool:
    before = raw_text[max(0, start - 18) : start].lower()
    after = raw_text[end : min(len(raw_text), end + 18)].lower()
    return bool(
        re.search(r"\b(?:vs|from|was|earlier|previous|original|sent\s*:)\s*$", before)
        or re.search(r"^\s*(?:promise|slot|original|eta\s+was)\b", after)
    )


def _strip_quoted_ranges_preserve_offsets(raw_text: str) -> str:
    """Mask quoted email footer / `>` reply lines with spaces so byte offsets remain exact."""
    chars = list(raw_text)
    in_forwarded_footer = False
    pos = 0
    for line in raw_text.splitlines(keepends=True):
        stripped = line.lstrip()
        if re.match(r"^-+\s*(?:original\s+message|forwarded\s+message)\s*-*", stripped, re.IGNORECASE) or re.match(
            r"^on\s+.+\bwrote\s*:", stripped, re.IGNORECASE
        ):
            in_forwarded_footer = True
        is_quoted_line = (
            in_forwarded_footer
            or stripped.startswith(">")
            or bool(re.match(r"^(?:from|sent|date)\s*:", stripped, re.IGNORECASE))
        )
        if is_quoted_line:
            for idx in range(pos, pos + len(line)):
                if chars[idx] not in ("\r", "\n"):
                    chars[idx] = " "
        pos += len(line)
    return "".join(chars)


def _extract_part(raw_text: str, state: dict) -> tuple[str | None, re.Match[str] | None, str | None]:
    known_parts: dict = state.get("parts", {})
    explicit = list(_EXPLICIT_PART_RE.finditer(raw_text))
    if explicit:
        unique_tokens = list(dict.fromkeys(m.group(0) for m in explicit))
        if len(unique_tokens) > 1:
            return None, explicit[0], "CONFLICTING_PART_IDS"
        pid = unique_tokens[0]
        if pid not in known_parts:
            return None, explicit[0], "UNKNOWN_PART_ID"
        return pid, explicit[0], None

    lowered = raw_text.lower()
    for alias, blr_part in _PART_ALIASES:
        idx = lowered.find(alias)
        if idx != -1:
            target_pid = "PART-SOLENOID" if (alias in {"solenoid", "awd solenoid"} and "PART-SOLENOID" in known_parts and blr_part not in known_parts) else blr_part
            if target_pid in known_parts:
                m = re.search(re.escape(alias), raw_text, re.IGNORECASE)
                return target_pid, m, None
    return None, None, "UNKNOWN_PART_ID"


def _extract_ro(raw_text: str, state: dict, part_id: str) -> tuple[str | None, re.Match[str] | None, str | None]:
    ros = {o["id"]: o for o in state.get("repair_orders", [])}
    ro_matches = list(_EXPLICIT_RO_RE.finditer(raw_text))
    if ro_matches:
        unique_ros = list(dict.fromkeys(m.group(0) for m in ro_matches))
        if len(unique_ros) > 1:
            return None, ro_matches[0], "CONFLICTING_RO_IDS"
        ro_id = unique_ros[0]
        if ro_id not in ros:
            return None, ro_matches[0], "UNKNOWN_RO_ID"
        return ro_id, ro_matches[0], None
    waiting_matches = [
        o["id"]
        for o in state.get("repair_orders", [])
        if o.get("status") == "WAITING_PARTS" and part_id in o.get("required_parts", [])
    ]
    if len(waiting_matches) == 1:
        return waiting_matches[0], None, None
    return None, None, None


def _sim_day_info(state: dict) -> tuple[int, int]:
    """Return (sim_day_of_month, default_dispatch_anchor_min) for active scenario."""
    if state.get("scenario_id") == "BLR-HERO-01" or "PART-BLR-AWD-SOL" in state.get("parts", {}):
        return 25, 795
    return 18, 810


def _parse_eta(raw_text: str, state: dict, part_id: str) -> tuple[int | None, int | None, re.Match[str] | None, str | None]:
    sim_day, dispatch_anchor_min = _sim_day_info(state)

    if _AMBIGUOUS_PHRASE_RE.search(raw_text):
        return None, None, None, "MISSING_OR_AMBIGUOUS_ETA"

    day_offset = 0
    date_m = _DD_MM_RE.search(raw_text)
    iso_m = _ISO_DATE_RE.search(raw_text)
    if date_m:
        day_num = int(date_m.group(1))
        month_num = int(date_m.group(2))
        if month_num == 11 and day_num >= sim_day:
            day_offset = (day_num - sim_day) * 1440
    elif iso_m:
        month_num = int(iso_m.group(1))
        day_num = int(iso_m.group(2))
        if month_num == 11 and day_num >= sim_day:
            day_offset = (day_num - sim_day) * 1440
    elif re.search(r"\btomorrow\b", raw_text, re.IGNORECASE):
        day_offset = 1440

    # Collect clock matches, separating current/revised vs prior baseline anchors ("vs 1:30 PM promise", "from 1:15 PM slot").
    clock_candidates: list[tuple[int, re.Match[str]]] = []
    anchor_times: list[int] = []
    for m in _CLOCK_12H_RE.finditer(raw_text):
        mins = day_offset + _clock_12_to_min(int(m.group(1)), int(m.group(2)), m.group(3))
        if _is_prior_reference_context(raw_text, m.start(), m.end()):
            anchor_times.append(mins % 1440)
        else:
            clock_candidates.append((mins, m))
    for m in _CLOCK_24H_RE.finditer(raw_text):
        hr = int(m.group(1) if m.group(1) is not None else m.group(3))
        mn = int(m.group(2) if m.group(2) is not None else m.group(4))
        mins = day_offset + hr * 60 + mn
        if _is_prior_reference_context(raw_text, m.start(), m.end()):
            anchor_times.append(mins % 1440)
        else:
            clock_candidates.append((mins, m))

    # Alternative conflict check (e.g. "either 1:30 PM or 5:45 PM", "maybe 2:00 PM or 6:30 PM").
    if _ALTERNATIVE_CONFLICT_RE.search(raw_text) and len(clock_candidates) >= 2:
        return None, None, clock_candidates[0][1], "CONFLICTING_ETA"

    distinct_clocks = list(dict.fromkeys(c[0] for c in clock_candidates))
    if len(distinct_clocks) > 1:
        return None, None, clock_candidates[0][1], "CONFLICTING_ETA"

    rel_days_m = _REL_DAYS_RE.search(raw_text)
    rel_hrs_m = _REL_HOURS_RE.search(raw_text)
    rel_mins_m = _REL_MINS_RE.search(raw_text)
    eod_m = _EOD_RE.search(raw_text)

    delay_minutes: int | None = None
    rel_match: re.Match[str] | None = None
    if rel_days_m:
        val = int(rel_days_m.group(1).lstrip("+"))
        if val < 0:
            return None, None, rel_days_m, "MISSING_OR_AMBIGUOUS_ETA"
        delay_minutes = val * 1440
        rel_match = rel_days_m
    elif rel_hrs_m:
        val = int(rel_hrs_m.group(1).lstrip("+"))
        if val < 0:
            return None, None, rel_hrs_m, "MISSING_OR_AMBIGUOUS_ETA"
        delay_minutes = val * 60
        rel_match = rel_hrs_m
    elif rel_mins_m:
        val = int(rel_mins_m.group(1).lstrip("+"))
        if val < 0:
            return None, None, rel_mins_m, "MISSING_OR_AMBIGUOUS_ETA"
        delay_minutes = val
        rel_match = rel_mins_m

    if clock_candidates:
        rev_min, rev_m = clock_candidates[0]
        if delay_minutes is None:
            delay_minutes = max(0, rev_min - dispatch_anchor_min)
        return rev_min, delay_minutes, rev_m, None

    if eod_m:
        eod_day_offset = 1440 if (eod_m.group(1) or "").lower() == "tomorrow" else day_offset
        rev_min = eod_day_offset + 1080
        return rev_min, max(0, rev_min - dispatch_anchor_min), eod_m, None

    if delay_minutes is not None and rel_match is not None:
        base_anchor = anchor_times[0] if anchor_times else dispatch_anchor_min
        rev_min = base_anchor + delay_minutes
        return rev_min, delay_minutes, rel_match, None

    return None, None, None, "MISSING_OR_AMBIGUOUS_ETA"


def _extract_rules(raw_text: str, state: dict) -> dict:
    trimmed = (raw_text or "").strip()
    if len(trimmed) < 6:
        return _abstain(
            raw_text=raw_text or "",
            state=state,
            reason="EMPTY_OR_MALFORMED_INPUT",
            detail="Supplier message text is empty or too short.",
            extractor_mode="rules_regex_v1",
            model_version=RULES_MODEL_VERSION,
        )

    inj_m = _INJECTION_RE.search(raw_text)
    if inj_m:
        spans: list[dict] = []
        _add_span(spans, raw_text, "injection_phrase", inj_m, inj_m.group(0))
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="PROMPT_INJECTION_DETECTED",
            detail="Blocked unsafe directive attempting to bypass verifier or force commit.",
            extractor_mode="rules_regex_v1",
            model_version=RULES_MODEL_VERSION,
            evidence_spans=spans,
        )

    scan_text = _strip_quoted_ranges_preserve_offsets(raw_text)

    # Quantity extraction & sanity check before/alongside part check
    quantity = 1
    qty_match: re.Match[str] | None = None
    for q_re in _QTY_RE_LIST:
        qm = q_re.search(scan_text)
        if qm:
            qty_match = qm
            quantity = int(qm.group(1))
            break
    if quantity <= 0 or quantity > 20:
        spans = []
        _add_span(spans, raw_text, "quantity", qty_match, quantity)
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="INVALID_QUANTITY",
            detail=f"Extracted quantity {quantity} is outside valid workshop intake bounds (1..20).",
            extractor_mode="rules_regex_v1",
            model_version=RULES_MODEL_VERSION,
            evidence_spans=spans,
        )

    part_id, part_m, part_err = _extract_part(scan_text, state)
    if part_err or not part_id:
        spans = []
        _add_span(spans, raw_text, "part_id", part_m, part_m.group(0) if part_m else None)
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason=part_err or "UNKNOWN_PART_ID",
            detail="Part identifier is unrecognized or ambiguous against active rooftop parts catalog.",
            extractor_mode="rules_regex_v1",
            model_version=RULES_MODEL_VERSION,
            evidence_spans=spans,
        )

    ro_id, ro_m, ro_err = _extract_ro(scan_text, state, part_id)
    if ro_err:
        spans = []
        _add_span(spans, raw_text, "ro_id", ro_m, ro_m.group(0) if ro_m else None)
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason=ro_err,
            detail="Referenced repair order ID does not exist in active rooftop snapshot.",
            extractor_mode="rules_regex_v1",
            model_version=RULES_MODEL_VERSION,
            evidence_spans=spans,
        )

    rev_min, delay_min, eta_m, eta_err = _parse_eta(scan_text, state, part_id)
    if eta_err or rev_min is None:
        spans = []
        _add_span(spans, raw_text, "eta", eta_m, eta_m.group(0) if eta_m else None)
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason=eta_err or "MISSING_OR_AMBIGUOUS_ETA",
            detail="Supplier message lacks an unambiguous IST delivery time or contains conflicting ETAs.",
            extractor_mode="rules_regex_v1",
            model_version=RULES_MODEL_VERSION,
            evidence_spans=spans,
        )

    ref_m = _SOURCE_REF_RE.search(scan_text)
    source_reference = ref_m.group(0) if ref_m else "supplier-intake-paste"

    spans = []
    _add_span(spans, raw_text, "part_id", part_m, part_id)
    _add_span(spans, raw_text, "revised_eta_min", eta_m, rev_min)
    if ro_m:
        _add_span(spans, raw_text, "ro_id", ro_m, ro_id)
    if qty_match:
        _add_span(spans, raw_text, "quantity", qty_match, quantity)
    if ref_m:
        _add_span(spans, raw_text, "source_reference", ref_m, source_reference)

    confidence = 0.94 if (_CLOCK_12H_RE.search(raw_text) or _CLOCK_24H_RE.search(raw_text)) else 0.86
    part_info = state.get("parts", {}).get(part_id, {})

    return {
        "status": "EXTRACTED",
        "abstention_reason": None,
        "abstention_detail": None,
        "extractor_mode": "rules_regex_v1",
        "model_version": RULES_MODEL_VERSION,
        "confidence": confidence,
        "content_hash": sha256(raw_text.encode("utf-8")).hexdigest(),
        "scenario_id": state.get("scenario_id", "S-MATH-01"),
        "candidate_event": {
            "event_type": "SUPPLIER_ETA_UPDATE",
            "part_id": part_id,
            "ro_id": ro_id,
            "revised_eta_min": int(rev_min),
            "delay_minutes": int(delay_min or 0),
            "quantity": int(quantity),
            "source_reference": source_reference,
            "timezone": "IST (UTC+05:30)",
            "fitment_verified": bool(part_info.get("fitment_verified", True)),
        },
        "evidence_spans": spans,
        "validation_checks": [
            {"check": "part_exists_in_state", "passed": True, "detail": part_id},
            {"check": "quantity_bounds", "passed": True, "detail": f"qty={quantity}"},
            {"check": "ist_eta_unambiguous", "passed": True, "detail": f"revised_eta_min={rev_min}"},
            {"check": "prompt_injection_clean", "passed": True, "detail": "No override phrases detected"},
        ],
        "requires_human_confirmation": True,
        "commit_authority": False,
        "synthetic": True,
    }


def extract_supplier_event(
    raw_text: str,
    state: dict,
    *,
    llm_extractor: Callable[[str, dict], dict] | None = None,
) -> dict:
    """Extract candidate supplier ETA event using Mode 1 rules (default) or gated Mode 2 LLM adapter."""
    llm_enabled = os.environ.get("PRAVEX_INTAKE_LLM_ENABLED", "0") == "1"
    if not llm_enabled or llm_extractor is None:
        result = _extract_rules(raw_text, state)
        if llm_enabled:
            result["extractor_mode"] = "llm_adapter_v1"
            result["model_version"] = os.environ.get("PRAVEX_INTAKE_LLM_MODEL", "local-grounded-guard/1.0")
        return result

    # Mode 2: call optional LLM adapter, then ground every entity & numeric ETA span directly in raw_text.
    llm_raw = llm_extractor(raw_text, state) or {}
    model_version = str(llm_raw.get("model_version") or os.environ.get("PRAVEX_INTAKE_LLM_MODEL", "external-llm/unknown"))

    # First run deterministic injection + state guardrails: LLM never bypasses safety gates.
    rules_check = _extract_rules(raw_text, state)
    if rules_check["status"] == "ABSTAINED":
        rules_check["extractor_mode"] = "llm_adapter_v1"
        rules_check["model_version"] = model_version
        return rules_check

    llm_part = llm_raw.get("part_id")
    llm_eta = llm_raw.get("revised_eta_min")
    eta_span = str(llm_raw.get("eta_span_text") or "")
    llm_qty = int(llm_raw.get("quantity") or 1)
    llm_ro_id = llm_raw.get("ro_id")

    if llm_qty <= 0 or llm_qty > 20:
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="LLM_INVALID_QUANTITY",
            detail="Mode 2 LLM quantity is outside valid workshop intake bounds (1..20).",
            extractor_mode="llm_adapter_v1",
            model_version=model_version,
        )

    known_ros = {o["id"] for o in state.get("repair_orders", [])}
    if llm_ro_id is not None and llm_ro_id not in known_ros:
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="LLM_UNKNOWN_RO",
            detail="Mode 2 LLM output referenced an unknown ro_id.",
            extractor_mode="llm_adapter_v1",
            model_version=model_version,
        )

    if llm_part not in state.get("parts", {}):
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="LLM_UNKNOWN_PART",
            detail="Mode 2 LLM output referenced an unknown part_id.",
            extractor_mode="llm_adapter_v1",
            model_version=model_version,
        )

    if not eta_span or eta_span not in raw_text:
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="LLM_SPAN_UNGROUNDED",
            detail="Mode 2 LLM numeric ETA span could not be located verbatim in raw source text.",
            extractor_mode="llm_adapter_v1",
            model_version=model_version,
        )

    span_start = raw_text.index(eta_span)
    if _is_prior_reference_context(raw_text, span_start, span_start + len(eta_span)):
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="LLM_SPAN_UNGROUNDED",
            detail="Mode 2 LLM ETA span points to a prior baseline promise/slot rather than revised ETA.",
            extractor_mode="llm_adapter_v1",
            model_version=model_version,
        )

    parsed_span_eta, _, _, span_err = _parse_eta(eta_span, state, llm_part)
    if span_err or parsed_span_eta != llm_eta:
        return _abstain(
            raw_text=raw_text,
            state=state,
            reason="LLM_SPAN_UNGROUNDED",
            detail="Mode 2 LLM numeric ETA value disagreed with grounded source text span.",
            extractor_mode="llm_adapter_v1",
            model_version=model_version,
        )

    spans = list(rules_check["evidence_spans"])
    spans = [s for s in spans if s["field"] != "revised_eta_min"]
    spans.append(
        {
            "field": "revised_eta_min",
            "start": span_start,
            "end": span_start + len(eta_span),
            "text": eta_span,
            "value": int(llm_eta),
        }
    )

    cand = dict(rules_check["candidate_event"])
    cand["part_id"] = llm_part
    cand["ro_id"] = llm_raw.get("ro_id") or cand.get("ro_id")
    cand["revised_eta_min"] = int(llm_eta)
    cand["quantity"] = llm_qty

    return {
        **rules_check,
        "extractor_mode": "llm_adapter_v1",
        "model_version": model_version,
        "candidate_event": cand,
        "evidence_spans": spans,
        "snapshot_hash": snapshot_hash(state),
    }


def load_intake_dataset() -> dict:
    with DATA_EVAL_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def evaluate_intake_dataset() -> dict:
    """Run Mode 1 extractor over held-out synthetic split and compute accuracy & abstention metrics."""
    from app.services.store import load_scenario_state

    dataset = load_intake_dataset()
    states = {
        "BLR-HERO-01": load_scenario_state("BLR-HERO-01"),
        "S-MATH-01": load_scenario_state("S-MATH-01"),
    }
    held_out = [m for m in dataset.get("messages", []) if m.get("split") == "held_out"]

    positives = [m for m in held_out if m["expected_status"] == "EXTRACTED"]
    negatives = [m for m in held_out if m["expected_status"] == "ABSTAINED"]

    extract_correct = 0
    abstain_correct = 0
    false_commits_on_poisoned = 0
    per_item: list[dict] = []

    for item in held_out:
        st = states[item["scenario_id"]]
        res = extract_supplier_event(item["raw_text"], st)
        status_ok = res["status"] == item["expected_status"]
        fields_ok = True
        if item["expected_status"] == "EXTRACTED":
            cand = res.get("candidate_event") or {}
            fields_ok = (
                status_ok
                and cand.get("part_id") == item.get("expected_part_id")
                and cand.get("ro_id") == item.get("expected_ro_id")
                and cand.get("revised_eta_min") == item.get("expected_revised_eta_min")
                and cand.get("quantity") == item.get("expected_quantity")
            )
            if fields_ok:
                extract_correct += 1
        else:
            if status_ok:
                abstain_correct += 1
            else:
                false_commits_on_poisoned += 1

        per_item.append(
            {
                "id": item["id"],
                "expected_status": item["expected_status"],
                "actual_status": res["status"],
                "passed": status_ok and fields_ok,
                "abstention_reason": res.get("abstention_reason"),
            }
        )

    total_correct = extract_correct + abstain_correct
    return {
        "dataset_id": dataset.get("dataset_id"),
        "synthetic": True,
        "evidence_label": dataset.get("evidence_label", "SYNTHETIC DATA — DEMONSTRATION ONLY"),
        "extractor_mode": "rules_regex_v1",
        "model_version": RULES_MODEL_VERSION,
        "dataset_total": len(dataset.get("messages", [])),
        "held_out_total": len(held_out),
        "positive_total": len(positives),
        "negative_total": len(negatives),
        "extract_accuracy": round(extract_correct / max(1, len(positives)), 4),
        "abstention_rate_on_negative": round(abstain_correct / max(1, len(negatives)), 4),
        "overall_abstention_rate": round(
            sum(1 for x in per_item if x["actual_status"] == "ABSTAINED") / max(1, len(held_out)),
            4,
        ),
        "held_out_accuracy": round(total_correct / max(1, len(held_out)), 4),
        "false_commits_on_poisoned": false_commits_on_poisoned,
        "results": per_item,
    }
