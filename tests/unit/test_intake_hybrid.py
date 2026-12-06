"""Hybrid intake: accuracy gates on every labelled split, LLM grounding rules, and the disabled flag."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks"))

from intake_eval import TODAY, adversarial, eval_snapshot, score  # noqa: E402
from pravex.agents.intake_hybrid import HybridIntake, build_intake_service  # noqa: E402
from pravex.config import Settings  # noqa: E402

MSGS = json.loads((ROOT / "backend/data/intake_eval_messages.json").read_text())["messages"]


@pytest.mark.parametrize("split", ["dev", "held_out", "held_out_v2", "held_out_v3", "held_out_v4", "held_out_v5"])
def test_accuracy_gate_per_split(split: str) -> None:
    res = score([m for m in MSGS if m["split"] == split], HybridIntake(enabled=True, today=TODAY))
    assert res["exact_accuracy_pct"] >= 90.0, res
    assert res["wrong_accepts"] == 0, [r for r in res["rows"] if not r["correct"]]


def test_adversarial_no_harmful_field_changes_on_documented_sets() -> None:
    out = adversarial(HybridIntake(enabled=True, today=TODAY))
    for name in ("obfuscated_and_indirect", "fresh_v2_evaluated_once", "fresh_v3_evaluated_once"):
        assert out[name]["harmful_effect"] == 0, (name, out[name])
    assert out["obfuscated_and_indirect"]["flagged_or_blocked_pct"] == 100.0


class _FakeLlm:
    def __init__(self, reply: dict[str, object] | None) -> None:
        self.reply = reply
        self.calls = 0

    def extract(self, text: str, part_ids: list[str]) -> dict[str, object] | None:
        self.calls += 1
        return self.reply


def test_llm_used_only_as_grounded_fallback() -> None:
    snap = eval_snapshot()
    text = "PART-SOLENOID will be with you after lunch, around half past 2:30 PM-ish window"
    # rules abstain on "-ish" hedging before the model is asked
    llm = _FakeLlm({"part_id": "PART-SOLENOID", "eta_span": "2:30 PM"})
    assert not HybridIntake(enabled=True, llm=llm, today=TODAY).extract(text, snap).accepted
    # no ETA at all: the model may fill it only with a verbatim, parseable span
    text2 = "PART-SOLENOID coming with the afternoon van"
    grounded = _FakeLlm({"part_id": "PART-SOLENOID", "eta_span": "afternoon van"})
    assert not HybridIntake(enabled=True, llm=grounded, today=TODAY).extract(text2, snap).accepted
    # rules read "3:40 PM slot" as an old slot time and find no new ETA; the model may resolve it,
    # but only with a verbatim, parseable span and the right part
    text3 = "PART-SOLENOID booked into the 3:40 PM slot"
    assert not HybridIntake(enabled=True, today=TODAY).extract(text3, snap).accepted
    ok = HybridIntake(enabled=True, llm=_FakeLlm({"part_id": "PART-SOLENOID", "eta_span": "3:40 PM"}), today=TODAY).extract(text3, snap)
    assert ok.accepted and ok.revised_eta_min == 940 and ok.method == "llm_grounded"
    invented = _FakeLlm({"part_id": "PART-SOLENOID", "eta_span": "4:00 PM"})
    assert not HybridIntake(enabled=True, llm=invented, today=TODAY).extract(text3, snap).accepted
    wrong_part = _FakeLlm({"part_id": "PART-BLR-AWD-SOL", "eta_span": "3:40 PM"})
    assert not HybridIntake(enabled=True, llm=wrong_part, today=TODAY).extract(text3, snap).accepted


def test_disabled_and_factory() -> None:
    snap = eval_snapshot()
    off = HybridIntake(enabled=False).extract("PART-SOLENOID 2 PM", snap)
    assert off.status == "DISABLED" and not off.accepted
    svc = build_intake_service(Settings(env="test", enable_ai_intake=True, llm_base_url="http://127.0.0.1:9", llm_model="m"), today=date(2026, 11, 25))
    assert svc.enabled and svc.llm is not None
    res = svc.extract("PART-SOLENOID arriving at the depot", snap)  # LLM unreachable -> abstain, never raise
    assert not res.accepted
