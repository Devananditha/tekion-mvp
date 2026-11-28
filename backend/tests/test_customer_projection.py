from app.services.customer_projection import build_customer_projection
from app.domain.scenario import build_scenario


def test_uncommitted_candidate_is_not_promoted_to_customer_promise():
    state = build_scenario()
    projection = build_customer_projection(state, None)
    assert projection["read_only"] is True
    assert projection["commit_capability"] is False
    assert all(p["forecast_source"] == "CURRENT_SYNTHETIC_BASELINE" for p in projection["promises"])
    assert all(p["promise_status"] == "FORECAST_ONLY" for p in projection["promises"])


def test_customer_projection_only_uses_committed_actions():
    state = build_scenario()
    committed = {"proposal_id": "approved-1", "actions": [
        {"repair_order_id": "RO-104", "end_min": 945}
    ]}
    projection = build_customer_projection(state, committed)
    ro104 = next(p for p in projection["promises"] if p["repair_reference"] == "RO-104")
    assert ro104["current_forecast_min"] == 945
    assert ro104["original_promise_min"] == 960
    assert ro104["promise_status"] == "ON_TRACK"
    assert ro104["forecast_source"] == "COMMITTED_VERIFIED_PLAN"
    assert projection["customer_notification_sent"] is False
