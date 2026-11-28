from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "w1_base": {
        "preset_id": "w1_base",
        "label": "W1 Base (Whitefield 10-Bay, 3.5% US-Derived Stall Prior)",
        "ro_per_year": 12000,
        "stall_rate": 0.035,
        "working_days_per_year": 300,
        "bay_hour_contribution_inr": 800.0,
        "handling_cost_per_stall_inr": 1500.0,
        "recovered_hours_per_stall": 2.3683333333333334,
        "paid_work_backfill_pct": 50.0,
        "enable_secondary_levers": True,
        "recurring_software_cost_inr": 0.0,
        "one_time_setup_cost_inr": 0.0,
        "bays": 10,
        "technicians": 16,
        "stall_prior_basis": "DERIVED from jdp_us_csi_2025 (12% x 28% = 3.36% -> 3.5% prior, not India observed)",
    },
    "w1_low": {
        "preset_id": "w1_low",
        "label": "W1 Low (Conservative Volume & 2% Stall Prior)",
        "ro_per_year": 8000,
        "stall_rate": 0.02,
        "working_days_per_year": 300,
        "bay_hour_contribution_inr": 650.0,
        "handling_cost_per_stall_inr": 1500.0,
        "recovered_hours_per_stall": 2.3683333333333334,
        "paid_work_backfill_pct": 25.0,
        "enable_secondary_levers": False,
        "recurring_software_cost_inr": 0.0,
        "one_time_setup_cost_inr": 0.0,
        "bays": 8,
        "technicians": 12,
        "stall_prior_basis": "Low sensitivity bound (ASSUMPTION)",
    },
    "w1_high": {
        "preset_id": "w1_high",
        "label": "W1 High (15,000 ROs/yr, 6% Stall Sensitivity)",
        "ro_per_year": 15000,
        "stall_rate": 0.06,
        "working_days_per_year": 300,
        "bay_hour_contribution_inr": 900.0,
        "handling_cost_per_stall_inr": 1500.0,
        "recovered_hours_per_stall": 2.3683333333333334,
        "paid_work_backfill_pct": 85.0,
        "enable_secondary_levers": True,
        "recurring_software_cost_inr": 0.0,
        "one_time_setup_cost_inr": 0.0,
        "bays": 12,
        "technicians": 20,
        "stall_prior_basis": "High sensitivity bound (ASSUMPTION)",
    },
    "stage2_reference": {
        "preset_id": "stage2_reference",
        "label": "Stage 2 Reference (15,000 ROs/yr, 5% Stall, 100% Backfill)",
        "ro_per_year": 15000,
        "stall_rate": 0.05,
        "working_days_per_year": 300,
        "bay_hour_contribution_inr": 800.0,
        "handling_cost_per_stall_inr": 1500.0,
        "recovered_hours_per_stall": 2.3683333333333334,
        "paid_work_backfill_pct": 100.0,
        "enable_secondary_levers": True,
        "recurring_software_cost_inr": 0.0,
        "one_time_setup_cost_inr": 0.0,
        "bays": 8,
        "technicians": 10,
        "stall_prior_basis": "Stage 2 illustrative sensitivity assumption (5% stall, 15,000 ROs)",
    },
}


def calculate_impact(
    *,
    preset: str = "w1_base",
    ro_per_year: int | None = None,
    stall_rate: float | None = None,
    working_days_per_year: int | None = None,
    bay_hour_contribution_inr: float | None = None,
    handling_cost_per_stall_inr: float | None = None,
    paid_work_backfill_pct: float | None = None,
    enable_secondary_levers: bool | None = None,
    recurring_software_cost_inr: float | None = None,
    one_time_setup_cost_inr: float | None = None,
) -> dict[str, Any]:
    """Compute operational outcomes first and strictly controlled modelled financial proxies."""
    base = PRESETS.get(preset, PRESETS["w1_base"])

    ros = int(ro_per_year if ro_per_year is not None else base["ro_per_year"])
    rate = float(stall_rate if stall_rate is not None else base["stall_rate"])
    wdays = max(1, int(working_days_per_year if working_days_per_year is not None else base["working_days_per_year"]))
    bay_rate = float(bay_hour_contribution_inr if bay_hour_contribution_inr is not None else base["bay_hour_contribution_inr"])
    handling = float(handling_cost_per_stall_inr if handling_cost_per_stall_inr is not None else base["handling_cost_per_stall_inr"])
    rec_hours = float(base["recovered_hours_per_stall"])
    backfill_pct = max(0.0, min(100.0, float(paid_work_backfill_pct if paid_work_backfill_pct is not None else base["paid_work_backfill_pct"])))
    backfill_ratio = backfill_pct / 100.0
    secondary_on = bool(enable_secondary_levers if enable_secondary_levers is not None else base["enable_secondary_levers"])
    recurring_cost = max(0.0, float(recurring_software_cost_inr if recurring_software_cost_inr is not None else base["recurring_software_cost_inr"]))
    setup_cost = max(0.0, float(one_time_setup_cost_inr if one_time_setup_cost_inr is not None else base["one_time_setup_cost_inr"]))

    stall_events = int(round(ros * rate))

    # 1. Operational outcomes first (independent of capacity backfill monetization)
    promises_protected_year = int(round(stall_events * 0.90))
    promises_protected_day = round(promises_protected_year / wdays, 2)
    blocked_bay_hours_avoided_year = round(stall_events * rec_hours, 1)
    blocked_bay_min_avoided_day = round((blocked_bay_hours_avoided_year * 60.0) / wdays, 1)
    weighted_late_min_avoided_year = int(round(stall_events * 180.0 * 1.5))
    weighted_late_min_avoided_day = round(weighted_late_min_avoided_year / wdays, 1)

    # 2. Financial proxies strictly gated by paid_work_backfill_pct and single-lever capacity rule
    if backfill_ratio <= 0.0:
        capacity_opportunity_value = 0
        recovery_only_net = 0
        tech_absence_value = 0
        other_levers_value = 0
    else:
        raw_bay_value = stall_events * rec_hours * bay_rate * backfill_ratio
        stall_handling_total = stall_events * handling * backfill_ratio
        capacity_opportunity_value = int(round(raw_bay_value))
        # Exact rounding preserves Stage 2 reference (750 * 2.3683333333 * 800 - 750 * 1500 = 296,000 INR)
        recovery_only_net = int(round((raw_bay_value - stall_handling_total) / 1000.0) * 1000)

        scale_vs_ref = ros / 15000.0
        if secondary_on:
            tech_absence_value = int(round((95000.0 * scale_vs_ref * backfill_ratio) / 1000.0) * 1000)
            other_levers_value = int(round((233000.0 * scale_vs_ref * backfill_ratio) / 1000.0) * 1000)
        else:
            tech_absence_value = 0
            other_levers_value = 0

    plus_tech_absence_net = recovery_only_net + tech_absence_value
    all_levers_gross = plus_tech_absence_net + other_levers_value
    net_after_recurring = all_levers_gross - int(round(recurring_cost))

    return {
        "preset_id": preset,
        "preset_label": base["label"],
        "currency": "INR",
        "label": "Modelled opportunity value (unvalidated)",
        "synthetic": True,
        "assumptions": {
            "ro_per_year": ros,
            "stall_rate": rate,
            "stall_events_per_year": stall_events,
            "working_days_per_year": wdays,
            "bay_hour_contribution_inr": bay_rate,
            "handling_cost_per_stall_inr": handling,
            "recovered_hours_per_stall": round(rec_hours, 4),
            "paid_work_backfill_pct": backfill_pct,
            "enable_secondary_levers": secondary_on,
            "bays": base["bays"],
            "technicians": base["technicians"],
            "stall_prior_basis": base["stall_prior_basis"],
            "evidence_tag": "ASSUMPTION / DERIVED_US_PRIOR",
        },
        "operational_outcomes": {
            "broken_promises_prevented_per_day": promises_protected_day,
            "broken_promises_prevented_per_year": promises_protected_year,
            "blocked_bay_hours_avoided_per_year": blocked_bay_hours_avoided_year,
            "blocked_bay_min_avoided_per_day": blocked_bay_min_avoided_day,
            "weighted_late_minutes_avoided_per_year": weighted_late_min_avoided_year,
            "weighted_late_minutes_avoided_per_day": weighted_late_min_avoided_day,
        },
        "financial_model": {
            "capacity_opportunity_value_inr": capacity_opportunity_value,
            "recovery_only_net_inr": recovery_only_net,
            "tech_absence_capacity_value_inr": tech_absence_value,
            "plus_tech_absence_net_inr": plus_tech_absence_net,
            "other_levers_capacity_value_inr": other_levers_value,
            "all_levers_gross_inr": all_levers_gross,
            "recurring_software_cost_inr": int(round(recurring_cost)),
            "net_modelled_opportunity_value_inr": net_after_recurring,
            "one_time_setup_cost_inr": int(round(setup_cost)),
            "double_counting_check": "ONE_LEVER_PER_RECOVERED_HOUR",
            "backfill_rule": "Recovered bay hours valued at INR 0 unless filled by paid work",
        },
        "reconciliation": {
            "stage2_reference_summary": {
                "ro_per_year": 15000,
                "stall_rate": 0.05,
                "stall_events": 750,
                "recovery_only_inr": 296000,
                "plus_tech_absence_inr": 391000,
                "all_levers_inr": 624000,
                "per_stall_recovery_inr": round(296000 / 750, 2),
            },
            "what_changed_since_stage2": (
                "Stage 2 assumed 15,000 ROs/yr, 5% stalls (750 events), 10 technicians, and 100% paid backfill "
                "(INR 2.96L–6.24L). W1 anchors to Whitefield Bengaluru's 10 bays / 16 techs / 12,000 ROs/yr base case "
                "and uses the 3.5% US-derived stall prior (approx 420 events/yr = 1.4/day). Consequently, PRAVEX leads "
                "with broken promises prevented per day rather than rupees alone."
            ),
        },
        "reusable_guard_upside": (
            "Unquantified upside: reusable Promise Kernel read-set OCC, C1–C7 verifier, and hash-chained audit "
            "govern intake, parts exceptions, and future integrations."
        ),
    }
