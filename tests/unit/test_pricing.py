"""Pricing: value-share cap and dealer-group discounts."""

from __future__ import annotations

from pravex.services.ledger import PriceBook, invoice_preview


def _ledger(promises: float, hours: float) -> dict:
    return {
        "totals": {"promises_protected": promises, "bay_hours_recovered": hours},
        "head_hash": "h",
        "verification": {"all_entries_verified": True, "audit_chain_ok": True},
    }


def test_outcome_fees_never_exceed_the_value_share_cap() -> None:
    pb = PriceBook(fee_per_bay_hour=400.0)  # a price book that would overcharge
    inv = invoice_preview(_ledger(10, 20), price=pb)
    outcome = sum(x["amount"] for x in inv["lines"][1:])
    assert outcome <= pb.value_share_cap * inv["verified_value"] + 0.01
    assert inv["lines"][-1]["unit"] == "adjustment"


def test_default_prices_sit_under_the_cap() -> None:
    inv = invoice_preview(_ledger(10, 20))
    assert all(x["unit"] != "adjustment" for x in inv["lines"])


def test_group_discounts() -> None:
    pb = PriceBook()
    assert pb.platform_fee(1) == 6000.0
    assert pb.platform_fee(10) == 5400.0
    assert pb.platform_fee(80) == 4800.0
