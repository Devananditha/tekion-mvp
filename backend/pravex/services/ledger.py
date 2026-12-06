"""Verified Promise Ledger: tamper-evident metering of the value PRAVEX delivers, and the bill.

Every recovery or protection run freezes a **billing basis** (promises protected and bay-hours
recovered against a named counterfactual) inside its evidence. The kernel writes the SHA-256 of that
basis into the hash-chained audit log in the same transaction that stores the run. A ledger entry
exists only when the run's proposal was COMMITTED by an approving human.

Verification re-derives everything a dealer would want to check:
  1. the audit chain is intact (nobody edited or deleted history);
  2. each stored basis still hashes to the value the audit log recorded at the time;
  3. each basis agrees with the planner evidence it was computed from;
  4. the ledger's own chain (each entry hashes the previous one) is intact.

Billing is on physical outcomes, never on dollars a model invented: a price per protected promise
and per recovered bay-hour, in the dealer's currency, set in the price book below. The dealer keeps
most of every verified rupee by construction (see ``PriceBook``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

from pravex.kernel.audit import verify_audit_chain

LEDGER_GENESIS = "PRAVEX-LEDGER-GENESIS"


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def basis_sha256(basis: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(basis).encode()).hexdigest()


@dataclass(frozen=True)
class PriceBook:
    """India price book (INR). Dealer value per unit comes from the ideation deck's planning assumptions."""

    currency: str = "INR"
    platform_fee_per_rooftop_month: float = 6000.0
    fee_per_promise: float = 150.0  # 10% of the INR 1,500 handling cost a broken promise causes
    fee_per_bay_hour: float = 160.0  # 20% of the INR 800 contribution per sellable bay-hour
    dealer_value_per_promise: float = 1500.0
    dealer_value_per_bay_hour: float = 800.0
    fee_per_network_transfer: float = 400.0  # Promise Network: per vehicle served same day at a sister store (~20% of its labour contribution)
    fee_per_quoted_promise_kept: float = 15.0  # Promise Quote: per quoted promise the DMS closes on time (~10% of the value it adds)
    value_share_cap: float = 0.20  # outcome fees never exceed this share of the verified value they bill for
    # all usage fees together (outcomes, quotes, transfers) stop at a monthly ceiling per rooftop, so PRAVEX
    # never costs a dealer more than a fraction of what it pays for its DMS (a sellable add-on, not a second DMS bill)
    outcome_fee_cap_per_month: float = 40_000.0
    # dealer-group platform-fee discounts: (rooftops at least, discount)
    group_discounts: tuple[tuple[int, float], ...] = ((10, 0.10), (50, 0.20))

    @classmethod
    def north_america(cls) -> PriceBook:
        """USD price book for Tekion's main market. Public anchors (2025-26): customer-pay effective labour
        rates of roughly $130-165/h (Reynolds and Reynolds Fixed Ops Golden Metrics; industry ELR benchmarks),
        an average customer-pay RO of $470 (NADA mid-2025). Contribution per resold bay-hour is taken as $100
        (about 70% of a $145 labour rate). The $60 handling cost of a broken promise (loaner, goodwill, advisor
        time) is a planning assumption, like the INR book's. Fees keep the same shares: 10% of a promise,
        20% of a bay-hour, a 20% value-share cap."""
        return cls(
            currency="USD",
            platform_fee_per_rooftop_month=249.0,
            fee_per_promise=6.0,
            fee_per_bay_hour=20.0,
            dealer_value_per_promise=60.0,
            dealer_value_per_bay_hour=100.0,
            fee_per_network_transfer=25.0,
            fee_per_quoted_promise_kept=0.75,
            outcome_fee_cap_per_month=2_000.0,
        )

    def platform_fee(self, group_rooftops: int = 1) -> float:
        disc = max((d for n, d in self.group_discounts if group_rooftops >= n), default=0.0)
        return round(self.platform_fee_per_rooftop_month * (1 - disc), 2)

    @property
    def dealer_share_min(self) -> float:
        """Smallest share of verified outcome value the dealer keeps (before the platform fee)."""
        return round(1.0 - max(self.fee_per_promise / self.dealer_value_per_promise, self.fee_per_bay_hour / self.dealer_value_per_bay_hour), 3)


def billing_basis(
    *,
    run_id: str,
    mode: str,
    counterfactual: str,
    broken_counterfactual: int,
    broken_pravex: int,
    spilled_min_counterfactual: int,
    spilled_min_pravex: int,
    saving_usd: float,
    expected_kept_before: float | None = None,
    expected_kept_after: float | None = None,
    protected_override: int | None = None,
) -> dict[str, Any]:
    """The frozen, hashed record of what this run is worth, against which counterfactual."""
    promises = protected_override if protected_override is not None else max(0, broken_counterfactual - broken_pravex)
    return {
        "run_id": run_id,
        "mode": mode,
        "counterfactual": counterfactual,
        "broken_promises_counterfactual": int(broken_counterfactual),
        "broken_promises_pravex": int(broken_pravex),
        "promises_protected": int(max(0, promises)),
        "bay_hours_recovered": round(max(0, spilled_min_counterfactual - spilled_min_pravex) / 60.0, 2),
        "modelled_saving_usd": round(saving_usd, 2),
        "expected_kept_before": expected_kept_before,
        "expected_kept_after": expected_kept_after,
        "evidence_label": "MODELLED_ON_SYNTHETIC_STATE",
    }


def _basis_consistent(payload: dict[str, Any]) -> bool:
    """The basis must agree with the planner evidence stored next to it."""
    b = payload.get("billing_basis") or {}
    if b.get("mode") == "recover":
        cf = (payload.get("baseline_costs") or {}).get(b.get("counterfactual"), {})
        mine = payload.get("pravex_cost") or {}
        return (
            int(cf.get("late_ro_count", -1)) == b.get("broken_promises_counterfactual")
            and int(mine.get("late_ro_count", -1)) == b.get("broken_promises_pravex")
            and int(b.get("promises_protected", -1)) == max(0, b["broken_promises_counterfactual"] - b["broken_promises_pravex"])
        )
    if b.get("mode") == "protect":
        before, after = b.get("expected_kept_before"), b.get("expected_kept_after")
        return (
            before is not None
            and after is not None
            and b.get("broken_promises_pravex", 99) <= b.get("broken_promises_counterfactual", -1)
            and int(b.get("promises_protected", -1)) >= b["broken_promises_counterfactual"] - b["broken_promises_pravex"]
        )
    return False


def build_ledger(runs: list[dict[str, Any]], statuses: dict[str, str], audit_rows: list[dict[str, Any]], price: PriceBook | None = None) -> dict[str, Any]:
    pb = price or PriceBook()
    chain_ok, broken_seq = verify_audit_chain(audit_rows)
    recorded: dict[str, str] = {}
    committed_at: dict[str, str] = {}
    commit_hash: dict[str, str] = {}
    for row in audit_rows:
        p = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
        if row["kind"] == "RECOVERY_RUN" and p.get("basis_sha256"):
            recorded[str(p["run_id"])] = str(p["basis_sha256"])
        elif row["kind"] == "COMMIT":
            committed_at[str(p["proposal_id"])] = str(row["at"])
            commit_hash[str(p["proposal_id"])] = str(row["row_hash"])

    entries: list[dict[str, Any]] = []
    prev = LEDGER_GENESIS
    problems: list[str] = []
    for r in runs:
        pid = str(r.get("proposal_id") or "")
        payload = r["payload"]
        basis = payload.get("billing_basis")
        if not pid or statuses.get(pid) != "COMMITTED" or not basis:
            continue
        run_id = str(r["run_id"])
        stored_hash = basis_sha256(basis)
        hash_ok = recorded.get(run_id) == stored_hash
        consistent = _basis_consistent(payload)
        if not hash_ok:
            problems.append(f"{run_id}: billing basis does not match the hash in the audit log")
        if not consistent:
            problems.append(f"{run_id}: billing basis disagrees with the planner evidence")
        verified = chain_ok and hash_ok and consistent
        promises = int(basis["promises_protected"]) if verified else 0
        hours = float(basis["bay_hours_recovered"]) if verified else 0.0
        fee = round(promises * pb.fee_per_promise + hours * pb.fee_per_bay_hour, 2)
        value = round(promises * pb.dealer_value_per_promise + hours * pb.dealer_value_per_bay_hour, 2)
        entry = {
            "seq": len(entries) + 1,
            "run_id": run_id,
            "proposal_id": pid,
            "mode": basis["mode"],
            "counterfactual": basis["counterfactual"],
            "committed_at": committed_at.get(pid),
            "commit_audit_hash": commit_hash.get(pid),
            "basis_sha256": stored_hash,
            "promises_protected": promises,
            "bay_hours_recovered": hours,
            "dealer_value": value,
            "fee": fee,
            "verified": verified,
            "prev_entry_hash": prev,
        }
        entry["entry_hash"] = hashlib.sha256(f"{prev}|{canonical({k: v for k, v in entry.items() if k != 'prev_entry_hash'})}".encode()).hexdigest()
        prev = entry["entry_hash"]
        entries.append(entry)

    promises = sum(e["promises_protected"] for e in entries)
    hours = round(sum(e["bay_hours_recovered"] for e in entries), 2)
    value = round(sum(e["dealer_value"] for e in entries), 2)
    fees = round(sum(e["fee"] for e in entries), 2)
    return {
        "currency": pb.currency,
        "entries": entries,
        "head_hash": prev,
        "totals": {
            "entries": len(entries),
            "verified_entries": sum(1 for e in entries if e["verified"]),
            "promises_protected": promises,
            "bay_hours_recovered": hours,
            "dealer_value": value,
            "outcome_fees": fees,
            "dealer_keeps": round(value - fees, 2),
            "dealer_keeps_share": round((value - fees) / value, 3) if value > 0 else None,
        },
        "verification": {
            "audit_chain_ok": chain_ok,
            "first_broken_audit_seq": broken_seq,
            "all_entries_verified": all(e["verified"] for e in entries),
            "problems": problems,
            "checks": [
                "audit chain intact",
                "each billing basis hashes to the value recorded in the audit log when the run was stored",
                "each billing basis agrees with the planner evidence",
                "a ledger entry exists only for a proposal a human approved and the kernel committed",
            ],
        },
        "price_book": asdict(pb) | {"dealer_share_min": pb.dealer_share_min},
        "label": "Outcomes are modelled against the stated counterfactual on synthetic data; in a pilot they are reconciled to DMS close times.",
    }


def invoice_preview(ledger: dict[str, Any], *, months: int = 1, price: PriceBook | None = None) -> dict[str, Any]:
    pb = price or PriceBook()
    t = ledger["totals"]
    platform = pb.platform_fee_per_rooftop_month * months
    lines = [
        {"item": "Platform fee (one rooftop)", "qty": months, "unit": "month", "rate": pb.platform_fee_per_rooftop_month, "amount": platform},
        {
            "item": "Verified promises protected",
            "qty": t["promises_protected"],
            "unit": "promise",
            "rate": pb.fee_per_promise,
            "amount": round(t["promises_protected"] * pb.fee_per_promise, 2),
        },
        {
            "item": "Verified bay-hours recovered",
            "qty": t["bay_hours_recovered"],
            "unit": "bay-hour",
            "rate": pb.fee_per_bay_hour,
            "amount": round(t["bay_hours_recovered"] * pb.fee_per_bay_hour, 2),
        },
    ]
    # value-share cap: outcome fees are never more than a fixed share of the value they bill for
    value = t["promises_protected"] * pb.dealer_value_per_promise + t["bay_hours_recovered"] * pb.dealer_value_per_bay_hour
    outcome = sum(float(x["amount"]) for x in lines[1:])
    cap = round(min(pb.value_share_cap * value, pb.outcome_fee_cap_per_month * months), 2)
    if outcome > cap:
        lines.append(
            {
                "item": f"Fee cap ({pb.value_share_cap:.0%} of verified value, at most {pb.outcome_fee_cap_per_month:,.0f} a month)",
                "qty": 1,
                "unit": "adjustment",
                "rate": round(cap - outcome, 2),
                "amount": round(cap - outcome, 2),
            }
        )
    total = round(sum(float(x["amount"]) for x in lines), 2)
    return {
        "currency": pb.currency,
        "verified_value": round(value, 2),
        "value_share_cap": cap,
        "lines": lines,
        "total": total,
        "ledger_head_hash": ledger["head_hash"],
        "verified": ledger["verification"]["all_entries_verified"] and ledger["verification"]["audit_chain_ok"],
        "label": "Preview on synthetic data. Unverified entries are billed at zero; bay-hours are billed when the DMS closes the work the same day.",
    }


# ----------------------------------------------------------------------------- business model
@dataclass(frozen=True)
class MarketAssumptions:
    """Ideation deck Table 9.2 (India), unvalidated planning assumptions, plus pilot-measured outcomes."""

    ros_per_year: int = 15000
    stall_rate: float = 0.05
    promises_protected_per_event: float = 0.0  # set from the benchmark (see PER_EVENT)
    bay_hours_per_event: float = 0.0
    cost_to_serve_per_rooftop_month: float = 3000.0  # INR: ~900 shared Postgres + planner compute, ~2,100 support and success
    onboarding_cost_per_rooftop: float = 25000.0  # DMS connection, shadow-mode setup, INR (one-off)


# Per stalled repair order (the deck's "stall event"):
#   promises_protected = share of the promise breaks today's practice suffers that PRAVEX prevents,
#                        measured on the synthetic benchmark (1 - PRAVEX broken / advisor-rule broken);
#                        a test checks it against docs/benchmark_results.json.
#   bay_hours_recovered = the deck's conservative planning assumption (Table 9.2 scenario), unvalidated.
PER_EVENT = {"promises_protected": 0.45, "bay_hours_recovered": 0.5}


def business_model(
    *, rooftops: tuple[int, ...] = (100, 500, 1000, 3000), price: PriceBook | None = None, market: MarketAssumptions | None = None
) -> dict[str, Any]:
    pb = price or PriceBook()
    mk = market or MarketAssumptions(promises_protected_per_event=PER_EVENT["promises_protected"], bay_hours_per_event=PER_EVENT["bay_hours_recovered"])
    events = mk.ros_per_year * mk.stall_rate
    promises = events * mk.promises_protected_per_event
    hours = events * mk.bay_hours_per_event
    dealer_value = promises * pb.dealer_value_per_promise + hours * pb.dealer_value_per_bay_hour
    outcome_fees = promises * pb.fee_per_promise + hours * pb.fee_per_bay_hour
    platform = pb.platform_fee_per_rooftop_month * 12
    revenue = platform + outcome_fees
    cost = mk.cost_to_serve_per_rooftop_month * 12
    per = {
        "events_per_year": round(events),
        "promises_protected_per_year": round(promises),
        "bay_hours_recovered_per_year": round(hours, 1),
        "dealer_value": round(dealer_value),
        "pravex_revenue": round(revenue),
        "dealer_net_gain": round(dealer_value - revenue),
        "dealer_roi_multiple": round(dealer_value / revenue, 1) if revenue else None,
        "cost_to_serve": round(cost),
        "gross_margin_pct": round(100 * (revenue - cost) / revenue, 1) if revenue else None,
        "payback_months_onboarding": round(mk.onboarding_cost_per_rooftop / max(1.0, (revenue - cost) / 12), 1),
    }
    scale = [
        {
            "rooftops": n,
            "dealer_value": round(dealer_value * n),
            "pravex_arr": round(revenue * n),
            "gross_profit": round((revenue - cost) * n),
        }
        for n in rooftops
    ]
    return {
        "currency": pb.currency,
        "assumptions": asdict(mk),
        "price_book": asdict(pb) | {"dealer_share_min": pb.dealer_share_min},
        "per_rooftop_year": per,
        "scale": scale,
        "tiers": [
            {
                "tier": "Shadow",
                "price": "Free for 30 days",
                "what": "Read-only overlay; the ledger shows what PRAVEX would have protected. Converts on evidence.",
            },
            {
                "tier": "Promise",
                "price": f"INR {pb.platform_fee_per_rooftop_month:,.0f} per rooftop per month + outcome fees",
                "what": (
                    "Live recovery, Promise Confidence, Promise Quote, approvals, verified ledger. Billed only on verified outcomes: "
                    f"INR {pb.fee_per_promise:,.0f} per promise protected, INR {pb.fee_per_bay_hour:,.0f} per bay-hour the DMS closes the same day, "
                    f"INR {pb.fee_per_quoted_promise_kept:,.0f} per quoted promise kept; outcome fees capped at {pb.value_share_cap:.0%} of verified value."
                ),
            },
            {
                "tier": "Group",
                "price": (
                    f"Platform fee -{int(pb.group_discounts[0][1] * 100)}% from {pb.group_discounts[0][0]} rooftops, "
                    f"-{int(pb.group_discounts[1][1] * 100)}% from {pb.group_discounts[1][0]}; "
                    f"INR {pb.fee_per_network_transfer:,.0f} per Promise Network transfer"
                ),
                "what": "Promise Network: sister stores' spare capacity offered at write-up, one ledger per group.",
            },
        ],
        "channel": "Distributed through Tekion's partner ecosystem inside the DMS; no separate sales motion per rooftop.",
        "label": "PLANNING_ASSUMPTIONS_NOT_OBSERVED: market inputs from the ideation deck (unvalidated); per-event outcomes from the synthetic benchmark.",
    }
