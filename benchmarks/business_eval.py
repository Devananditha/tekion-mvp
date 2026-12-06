"""Profit and loss from the real-data results: for the dealer, for PRAVEX, and at Tekion scale.

Reads the measured outcomes (docs/public_data_results.json, promise_quote_results.json,
promise_network_results.json) and prices them in two regions:

  india          : the INR price book and the ideation deck's unit values (unvalidated)
  north_america  : the USD price book (``PriceBook.north_america``), anchored on public 2025-26 US figures:
                   NADA's 276 M repair orders over 16,972 franchised dealers (~16,260 ROs per rooftop a year),
                   customer-pay labour rates of roughly $130-165 an hour; promise handling cost assumed

Four cases, generous to harsh (deck, conservative, promises_only, loss), then two checks that the deck
cannot give: a one-at-a-time sensitivity (tornado) of every assumption +/-50 %, and a Monte Carlo over all of
them at once, which reports how likely the dealer and PRAVEX are to come out ahead.

Writes docs/business_results.json. Usage: python benchmarks/business_eval.py
"""

from __future__ import annotations

import json
import math
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from pravex.services.ledger import MarketAssumptions, PriceBook  # noqa: E402

D = ROOT / "docs"
CASES = {
    "deck": {"resale": 1.0, "confirmed": 1.0, "hours": True, "addons": 1.0},
    "conservative": {"resale": 0.5, "confirmed": 0.8, "hours": True, "addons": 1.0},
    "promises_only": {"resale": 0.0, "confirmed": 0.0, "hours": False, "addons": 1.0},
    "loss": {"resale": 0.0, "confirmed": 0.0, "hours": False, "addons": 0.5},
}
ANNUAL_CHURN = 0.08
TEKION_ROOFTOPS = 3000
REGIONS = {
    "india": {
        "price": PriceBook(),
        "cost_month": MarketAssumptions().cost_to_serve_per_rooftop_month,
        "cac": 75_000.0,
        "typical_visits": 15_000,
        "unit": 1e5,
        "unit_name": "lakh INR",
    },
    "north_america": {
        "price": PriceBook.north_america(),
        "cost_month": 400.0,
        "cac": 2_500.0,
        "typical_visits": 16_260,
        "unit": 1e3,
        "unit_name": "thousand USD",
    },
}
# assumptions the tornado and the Monte Carlo vary (multipliers on the base value)
FACTORS = ("stall_rate", "promises_per_stall", "hours_per_stall", "value_per_promise", "resale", "quote_gain", "network", "cost_to_serve", "cac")


def rooftop_pnl(visits: float, case: dict, pub: dict, quote: dict, net: dict, region: dict, f: dict[str, float] | None = None, group_rooftops: int = 4) -> dict:
    f = {k: 1.0 for k in FACTORS} | (f or {})
    pb: PriceBook = region["price"]
    biz = pub["vw"]["business_at_this_dealer"]
    stalls = visits * MarketAssumptions().stall_rate * f["stall_rate"]
    promises = stalls * biz["promises_protected_per_stall"] * f["promises_per_stall"]
    hours = stalls * biz["bay_hours_recovered_per_stall"] * f["hours_per_stall"]
    q = quote["summary"]
    lf = q["like_for_like_both_same_day"]
    share = lf["vehicles"] / q["vehicles"]
    quote_kept = visits * (lf["kept_quote90_pct"] - lf["kept_habit_pct"]) / 100 * share * case["addons"] * f["quote_gain"]
    quoted_kept_all = visits * lf["kept_quote90_pct"] / 100 * share * case["addons"]  # billable: every quoted promise closed on time
    n = net["summary"]["per_store_per_year"]
    scale = visits / 25_476 * case["addons"] * f["network"]
    transfers, net_hours = n["transfers"] * scale, n["labour_hours_sold_today"] * scale
    vpp = pb.dealer_value_per_promise * f["value_per_promise"]
    resale = min(1.0, case["resale"] * f["resale"])
    value = {
        "recovery_promises": promises * vpp,
        "recovery_bay_hours": hours * pb.dealer_value_per_bay_hour * resale,
        "quote_promises": quote_kept * vpp,
        "network_same_day_hours": net_hours * pb.dealer_value_per_bay_hour,  # new same-day work at a sister store: sold, not resold
    }
    billed_hours = hours * case["confirmed"] if case["hours"] else 0.0
    outcome_fees = promises * pb.fee_per_promise + billed_hours * pb.fee_per_bay_hour
    billed_value = promises * vpp + billed_hours * pb.dealer_value_per_bay_hour * resale
    outcome_fees = min(outcome_fees, pb.value_share_cap * billed_value)  # the value-share cap protects the dealer in bad cases
    usage = {
        "outcomes": outcome_fees,
        "network_transfers": transfers * pb.fee_per_network_transfer,
        "quoted_promises_kept": quoted_kept_all * pb.fee_per_quoted_promise_kept,
    }
    ceiling = 12 * pb.outcome_fee_cap_per_month  # every usage fee together stops at the monthly ceiling
    scale_down = min(1.0, ceiling / sum(usage.values())) if sum(usage.values()) else 1.0
    fees = {"platform": 12 * pb.platform_fee(group_rooftops), **{k: x * scale_down for k, x in usage.items()}}
    v, fe = sum(value.values()), sum(fees.values())
    cost = 12 * region["cost_month"] * f["cost_to_serve"]
    cac = region["cac"] * f["cac"]
    margin = fe - cost
    ltv = margin * sum((1 - ANNUAL_CHURN) ** y for y in range(5))
    return {
        "visits_per_year": round(visits),
        "dealer_value": {k: round(x) for k, x in value.items()} | {"total": round(v)},
        "pravex_fees": {k: round(x) for k, x in fees.items()} | {"total": round(fe)},
        "dealer_net": round(v - fe),
        "dealer_roi_multiple": round(v / fe, 1),
        "pravex_value_capture_pct": round(100 * fe / v, 1),
        "pravex_gross_profit": round(margin),
        "pravex_gross_margin_pct": round(100 * margin / fe, 1),
        "cac_payback_months": round(cac / (margin / 12), 1) if margin > 0 else None,
        "ltv_5y_to_cac": round(ltv / cac, 1),
    }


def tornado(region: dict, pub: dict, quote: dict, net: dict) -> list[dict]:
    """One assumption at a time, x0.5 and x1.5, on a typical rooftop in the conservative case."""
    base = rooftop_pnl(region["typical_visits"], CASES["conservative"], pub, quote, net, region)
    rows = []
    for k in FACTORS:
        lo = rooftop_pnl(region["typical_visits"], CASES["conservative"], pub, quote, net, region, {k: 0.5})
        hi = rooftop_pnl(region["typical_visits"], CASES["conservative"], pub, quote, net, region, {k: 1.5})
        rows.append(
            {
                "assumption": k,
                "dealer_net_low": lo["dealer_net"],
                "dealer_net_high": hi["dealer_net"],
                "pravex_profit_low": lo["pravex_gross_profit"],
                "pravex_profit_high": hi["pravex_gross_profit"],
                "dealer_swing": abs(hi["dealer_net"] - lo["dealer_net"]),
            }
        )
    rows.sort(key=lambda r: -r["dealer_swing"])
    return [{"base_dealer_net": base["dealer_net"], "base_pravex_profit": base["pravex_gross_profit"]}, *rows]


def monte_carlo(region: dict, pub: dict, quote: dict, net: dict, n: int = 10_000, seed: int = 7) -> dict:
    """Every assumption drawn at once (log-uniform, x0.33 to x3 for the deck's unit values and stall rate,
    x0.5 to x1.5 for measured outcomes, x1 to x3 for costs); case: conservative billing."""
    rng = random.Random(seed)

    def lu(a: float, b: float) -> float:
        return float(2 ** rng.uniform(math.log2(a), math.log2(b)))

    nets, profits, rois = [], [], []
    for _ in range(n):
        f = {
            "stall_rate": lu(1 / 3, 3),
            "value_per_promise": lu(1 / 3, 3),
            "resale": lu(1 / 3, 2),
            "promises_per_stall": lu(0.5, 1.5),
            "hours_per_stall": lu(0.5, 1.5),
            "quote_gain": lu(0.5, 1.5),
            "network": lu(0.5, 1.5),
            "cost_to_serve": lu(1, 3),
            "cac": lu(1, 3),
        }
        r = rooftop_pnl(region["typical_visits"], CASES["conservative"], pub, quote, net, region, f)
        nets.append(r["dealer_net"])
        profits.append(r["pravex_gross_profit"])
        rois.append(r["dealer_roi_multiple"])
    nets.sort()
    profits.sort()
    return {
        "draws": n,
        "p_dealer_gains": round(sum(x > 0 for x in nets) / n, 4),
        "p_dealer_roi_above_3x": round(sum(x > 3 for x in rois) / n, 4),
        "p_pravex_profitable": round(sum(x > 0 for x in profits) / n, 4),
        "dealer_net_p5_median_p95": [nets[int(0.05 * n)], round(statistics.median(nets)), nets[int(0.95 * n)]],
        "pravex_profit_p5_median_p95": [profits[int(0.05 * n)], round(statistics.median(profits)), profits[int(0.95 * n)]],
    }


def main() -> None:
    pub = json.loads((D / "public_data_results.json").read_text())
    quote = json.loads((D / "promise_quote_results.json").read_text())
    net = json.loads((D / "promise_network_results.json").read_text())
    vw = pub["vw"]["business_at_this_dealer"]["annual_service_visits"]
    out: dict = {}
    for rname, region in REGIONS.items():
        r: dict = {"vw_dealer": {}, "typical_rooftop": {}, "tekion_scale": {}, "currency": region["price"].currency}
        for name, case in CASES.items():
            r["vw_dealer"][name] = rooftop_pnl(vw, case, pub, quote, net, region)
            t = rooftop_pnl(region["typical_visits"], case, pub, quote, net, region)
            r["typical_rooftop"][name] = t
            r["tekion_scale"][name] = {
                "rooftops": TEKION_ROOFTOPS,
                "pravex_arr": round(TEKION_ROOFTOPS * t["pravex_fees"]["total"]),
                "gross_profit": round(TEKION_ROOFTOPS * t["pravex_gross_profit"]),
                "dealer_value": round(TEKION_ROOFTOPS * t["dealer_value"]["total"]),
            }
        r["tornado_typical_conservative"] = tornado(region, pub, quote, net)
        r["monte_carlo_typical"] = monte_carlo(region, pub, quote, net)
        r["assumptions"] = {
            "price_book": {
                k: getattr(region["price"], k)
                for k in (
                    "currency",
                    "platform_fee_per_rooftop_month",
                    "fee_per_promise",
                    "fee_per_bay_hour",
                    "fee_per_network_transfer",
                    "fee_per_quoted_promise_kept",
                    "value_share_cap",
                    "dealer_value_per_promise",
                    "dealer_value_per_bay_hour",
                )
            },
            "cac": region["cac"],
            "cost_to_serve_month": region["cost_month"],
            "typical_visits": region["typical_visits"],
            "annual_churn": ANNUAL_CHURN,
        }
        out[rname] = r
        u, un = region["unit"], region["unit_name"]
        print(f"== {rname} ({un})")
        for who in ("vw_dealer", "typical_rooftop"):
            for name, x in r[who].items():
                print(
                    f"  {who:15s} {name:14s} value {x['dealer_value']['total'] / u:8.1f}  fees {x['pravex_fees']['total'] / u:6.1f}  net {x['dealer_net'] / u:8.1f}  ROI {x['dealer_roi_multiple']:4.1f}x  margin {x['pravex_gross_margin_pct']}%  payback {x['cac_payback_months']} mo"
                )
        print(
            "  tornado (dealer net, typical, conservative):",
            [(t["assumption"], round(t["dealer_net_low"] / u, 1), round(t["dealer_net_high"] / u, 1)) for t in r["tornado_typical_conservative"][1:4]],
        )
        print("  monte carlo:", r["monte_carlo_typical"])
    out["label"] = (
        "Outcomes measured on public real days (VW history, modelled times). Unit values, stall rate, CAC, churn and cost to serve are planning assumptions; the tornado and Monte Carlo show how much each matters."
    )
    (D / "business_results.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
