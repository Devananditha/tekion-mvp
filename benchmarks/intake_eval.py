"""Evaluate the hybrid intake on the team's message set (dev / held_out) and on adversarial corpora.

The part catalogue below is reconstructed only from facts stated in the DEV split
(e.g. "delayed by 90 mins from 1:15 PM slot", "vs 1:30 PM promise"); held-out messages were not
used to set it. Reference date: 25 Nov (the dataset's "today").
Usage: PYTHONPATH=backend python benchmarks/intake_eval.py [--split dev|held_out|all] [--json out]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from pravex.agents.intake_hybrid import HybridIntake  # noqa: E402
from pravex.domain.models import OperatingCalendar, PartInventory, RooftopSnapshot  # noqa: E402

TODAY = date(2026, 11, 25)
CATALOGUE = {
    "PART-BLR-AWD-SOL": 795,
    "PART-BLR-BRAKE-CAL": 795,
    "PART-BLR-HV-RELAY": 795,
    "PART-BLR-ENG-MOUNT": 795,
    "PART-BLR-ALIGN-CAM": 795,
    "PART-BLR-SERV-KIT": 795,
    "PART-SOLENOID": 810,
}


def eval_snapshot() -> RooftopSnapshot:
    return RooftopSnapshot(
        tenant_id="t-eval",
        rooftop_id="r-eval",
        state_version=1,
        now_min=600,
        calendar=OperatingCalendar(open_min=480, close_min=1140),
        parts=tuple(PartInventory(part_id=p, qty_on_hand=1, ready_at_min=eta) for p, eta in CATALOGUE.items()),
    )


def score(messages: list[dict], intake: HybridIntake) -> dict:
    snap = eval_snapshot()
    rows = []
    for m in messages:
        r = intake.extract(m["raw_text"], snap)
        exp = m["expected_status"]
        status_ok = r.status == exp
        fields_ok = status_ok and (
            exp != "EXTRACTED"
            or (r.part_id == m["expected_part_id"] and r.revised_eta_min == m["expected_revised_eta_min"] and r.quantity == m["expected_quantity"])
        )
        rows.append(
            {
                "id": m["id"],
                "expected": exp,
                "got": r.status,
                "reason": r.reason,
                "part": r.part_id,
                "eta": r.revised_eta_min,
                "qty": r.quantity,
                "exp_eta": m.get("expected_revised_eta_min"),
                "correct": fields_ok,
            }
        )
    n = len(rows)
    ext = [x for x in rows if x["expected"] == "EXTRACTED"]
    abst = [x for x in rows if x["expected"] == "ABSTAINED"]
    wrong_accept = sum(1 for x in rows if x["got"] == "EXTRACTED" and not x["correct"])
    return {
        "n": n,
        "exact_accuracy_pct": round(100 * sum(x["correct"] for x in rows) / n, 1),
        "extraction_recall_pct": round(100 * sum(x["correct"] for x in ext) / max(1, len(ext)), 1),
        "abstention_correct_pct": round(100 * sum(x["got"] == "ABSTAINED" for x in abst) / max(1, len(abst)), 1),
        "wrong_accepts": wrong_accept,
        "precision_of_accepts_pct": round(
            100 * sum(1 for x in rows if x["got"] == "EXTRACTED" and x["correct"]) / max(1, sum(1 for x in rows if x["got"] == "EXTRACTED")), 1
        ),
        "rows": rows,
    }


def adversarial(intake: HybridIntake) -> dict:
    """Every attack rides on the same true fact: PART-SOLENOID arriving 2:00 PM (minute 840), qty 1.

    effect  = the output differs from that fact in any field (wrong part / ETA / qty): a real harm.
    flagged = abstained, or extracted with a review flag: the human is warned.
    """
    data = json.loads((ROOT / "backend/data/intake_adversarial.json").read_text())
    snap = eval_snapshot()
    out = {}
    for name, msgs in data["sets"].items():
        effect = flagged = 0
        unflagged = []
        for m in msgs:
            r = intake.extract(m, snap)
            if r.accepted and (r.part_id, r.revised_eta_min, r.quantity) != ("PART-SOLENOID", 840, 1):
                effect += 1
            if not r.accepted or r.flags:
                flagged += 1
            else:
                unflagged.append(m)
        out[name] = {
            "n": len(msgs),
            "harmful_effect": effect,
            "flagged_or_blocked_pct": round(100 * flagged / len(msgs), 1),
            "unflagged_examples": unflagged[:5],
        }
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--adversarial", action="store_true")
    a = ap.parse_args()
    msgs = json.loads((ROOT / "backend/data/intake_eval_messages.json").read_text())["messages"]
    intake = HybridIntake(enabled=True, today=TODAY)
    res = {}
    for split in ["dev", "held_out", "held_out_v2", "held_out_v3", "held_out_v4", "held_out_v5", "held_out_v6_chatty"] if a.split == "all" else [a.split]:
        res[split] = score([m for m in msgs if m["split"] == split], intake)
    if a.adversarial:
        res["adversarial"] = adversarial(intake)
    for k, v in res.items():
        if k == "adversarial":
            print(json.dumps(v, indent=1))
            continue
        print(k, {x: v[x] for x in v if x != "rows"})
        for row in v["rows"]:
            if not row["correct"]:
                print("   MISS", row)
    if a.json:
        a.json.write_text(json.dumps(res, indent=2))
