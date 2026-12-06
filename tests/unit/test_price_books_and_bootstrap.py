"""North America price book, the monthly fee ceiling, and the bootstrap helper used for every CI."""

from __future__ import annotations

import random

from benchmarks.stats import bootstrap, ci_pct, ratio_of_sums

from pravex.services.ledger import PriceBook, invoice_preview


def _ledger(promises: float, hours: float) -> dict:
    return {
        "totals": {"promises_protected": promises, "bay_hours_recovered": hours},
        "head_hash": "h",
        "verification": {"all_entries_verified": True, "audit_chain_ok": True},
    }


def test_north_america_book_is_usd_with_a_monthly_ceiling() -> None:
    pb = PriceBook.north_america()
    assert pb.currency == "USD" and pb.platform_fee_per_rooftop_month == 249
    assert pb.outcome_fee_cap_per_month == 2_000
    # every unit fee leaves the dealer most of the value it bills for
    assert pb.fee_per_promise <= 0.2 * pb.dealer_value_per_promise
    assert pb.fee_per_bay_hour <= 0.2 * pb.dealer_value_per_bay_hour


def test_outcome_fees_stop_at_the_ceiling_and_the_value_share() -> None:
    pb = PriceBook.north_america()
    big = invoice_preview(_ledger(2_000, 1_000), price=pb)  # $12k + $20k of usage in one month
    assert big["total"] == pb.platform_fee_per_rooftop_month + pb.outcome_fee_cap_per_month
    small = invoice_preview(_ledger(3, 0), price=pb)
    assert small["total"] == pb.platform_fee_per_rooftop_month + 3 * pb.fee_per_promise  # under both caps: no adjustment
    three = invoice_preview(_ledger(2_000, 1_000), price=pb, months=3)
    assert three["total"] == 3 * (pb.platform_fee_per_rooftop_month + pb.outcome_fee_cap_per_month)
    for inv in (big, small, three):
        outcome = sum(x["amount"] for x in inv["lines"][1:])
        assert outcome <= pb.value_share_cap * inv["verified_value"] + 0.01


def test_india_book_keeps_its_rupee_ceiling() -> None:
    pb = PriceBook()
    assert pb.currency == "INR" and pb.outcome_fee_cap_per_month == 40_000


def test_bootstrap_interval_contains_the_estimate_and_narrows_with_more_days() -> None:
    rng = random.Random(1)
    days = [{"p": rng.randint(2, 8), "a": rng.randint(8, 14)} for _ in range(200)]
    f = ratio_of_sums("p", "a")
    est = f(days)
    lo, hi = bootstrap(days, f)
    assert lo <= est <= hi
    lo_s, hi_s = bootstrap(days[:20], f)
    assert hi_s - lo_s > hi - lo
    assert ci_pct(days, f) == [round(100 * lo, 1), round(100 * hi, 1)]
    assert bootstrap(days, f) == (lo, hi)  # seeded: reproducible
