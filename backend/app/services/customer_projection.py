from __future__ import annotations

from typing import Any


def build_customer_projection(state: dict[str, Any], committed: dict[str, Any] | None) -> dict[str, Any]:
    """Customer-safe, read-only view over existing state and the latest committed proposal."""
    actions = {a["repair_order_id"]: a for a in (committed or {}).get("actions", [])}
    proposal_id = (committed or {}).get("proposal_id")
    promises = []
    for order in state.get("repair_orders", []):
        action = actions.get(order["id"])
        forecast = int(action["end_min"]) if action else int(order["end_min"])
        original = int(order["promise_min"])
        if not committed:
            status = "FORECAST_ONLY"
        elif forecast <= original:
            status = "ON_TRACK"
        else:
            status = "REVIEW_REQUIRED"
        promises.append({
            "repair_reference": order["id"],
            "service_description": order.get("concern", "Service in progress"),
            "original_promise_min": original,
            "current_forecast_min": forecast,
            "promise_status": status,
            "forecast_source": "COMMITTED_VERIFIED_PLAN" if committed else "CURRENT_SYNTHETIC_BASELINE",
            "proposal_id": proposal_id,
            "evidence": "SYNTHETIC DEMONSTRATION — NOT A LIVE CUSTOMER RECORD",
        })
    return {
        "scenario_id": state.get("scenario_id"),
        "state_version": state.get("state_version"),
        "read_only": True,
        "commit_capability": False,
        "customer_notification_sent": False,
        "evidence": "SYNTHETIC DEMONSTRATION — NOT A LIVE CUSTOMER RECORD",
        "promises": promises,
    }
