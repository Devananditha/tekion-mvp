from __future__ import annotations

import json

from app.adapters.readonly_overlay import SyntheticDmsOverlayAdapter


def test_w8_readonly_overlay_adapter_contract():
    adapter = SyntheticDmsOverlayAdapter()
    assert adapter.write_back_enabled is False

    snap = adapter.fetch_rooftop_snapshot(
        tenant_id="tenant-demo",
        rooftop_id="blr-whitefield-01",
        scenario_id="BLR-HERO-01",
    )
    contract = snap["overlay_contract"]
    assert contract["mode"] == "READ_ONLY_OVERLAY"
    assert contract["host_dms_authoritative"] is True
    assert contract["write_back_enabled"] is False
    assert contract["pii_present"] is False

    # Zero PII keys leaked in fetched overlay snapshot
    raw = json.dumps(snap).lower()
    for pii_field in ("phone", "email", "address", "license_plate", "vin_number"):
        assert pii_field not in raw

    staged = adapter.stage_simulated_intents(
        "tenant-demo",
        [{"action_type": "UPDATE_PROMISE_DRAFT", "payload": {"repair_order_id": "RO-BLR-014"}}],
    )
    assert staged["external_write_executed"] is False
    assert staged["dispatch_mode"] == "SIMULATED_PENDING_LOCAL_ONLY"
    assert staged["staged_count"] == 1
