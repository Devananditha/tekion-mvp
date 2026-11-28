from __future__ import annotations

from typing import Protocol

from app.services.store import load_scenario_state


class HostDmsOverlayAdapter(Protocol):
    """Contract for partner-approved, read-only host DMS snapshot ingestion and simulated intent staging."""

    adapter_id: str
    write_back_enabled: bool

    def fetch_rooftop_snapshot(self, tenant_id: str, rooftop_id: str, scenario_id: str) -> dict: ...

    def stage_simulated_intents(self, tenant_id: str, intents: list[dict]) -> dict: ...


class SyntheticDmsOverlayAdapter:
    """Prototype overlay adapter reading local synthetic scenarios; never dispatches external writes."""

    adapter_id = "synthetic-readonly-overlay/1.0"
    write_back_enabled = False

    def fetch_rooftop_snapshot(
        self,
        tenant_id: str = "tenant-demo",
        rooftop_id: str = "roof-demo",
        scenario_id: str = "BLR-HERO-01",
    ) -> dict:
        state = load_scenario_state(scenario_id)
        return {
            **state,
            "tenant_id": tenant_id,
            "rooftop_id": rooftop_id,
            "overlay_contract": {
                "adapter_id": self.adapter_id,
                "mode": "READ_ONLY_OVERLAY",
                "host_dms_authoritative": True,
                "write_back_enabled": self.write_back_enabled,
                "pii_present": False,
            },
        }

    def stage_simulated_intents(self, tenant_id: str, intents: list[dict]) -> dict:
        return {
            "adapter_id": self.adapter_id,
            "tenant_id": tenant_id,
            "dispatch_mode": "SIMULATED_PENDING_LOCAL_ONLY",
            "external_write_executed": False,
            "staged_count": len(intents),
        }
