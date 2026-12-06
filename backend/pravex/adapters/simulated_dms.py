"""Fault-injection DMS adapter proving exact-once downstream application."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pravex.adapters.protocols import DeliveryReceipt
from pravex.domain.errors import DeliveryRejectedError, DeliveryTimeoutError


@dataclass
class FaultProfile:
    drop_next: int = 0
    timeout_after_apply_next: int = 0
    reject_next: int = 0


class SimulatedDms:
    def __init__(self, faults: FaultProfile | None = None) -> None:
        self.faults = faults or FaultProfile()
        self._applied: dict[str, DeliveryReceipt] = {}
        self.deliver_calls: int = 0
        self.apply_count: int = 0

    def deliver(self, action_type: str, payload: dict[str, Any], idempotency_key: str) -> DeliveryReceipt:
        self.deliver_calls += 1
        if self.faults.drop_next > 0:
            self.faults.drop_next -= 1
            raise DeliveryTimeoutError("Simulated network drop before apply.")
        if self.faults.reject_next > 0:
            self.faults.reject_next -= 1
            raise DeliveryRejectedError("Simulated transient 503 from DMS.")
        if idempotency_key in self._applied:
            return DeliveryReceipt(idempotency_key, self._applied[idempotency_key].external_ref, "ALREADY_APPLIED")
        receipt = DeliveryReceipt(idempotency_key, f"DMS-{len(self._applied) + 1:06d}", "APPLIED")
        self._applied[idempotency_key] = receipt
        self.apply_count += 1
        if self.faults.timeout_after_apply_next > 0:
            self.faults.timeout_after_apply_next -= 1
            raise DeliveryTimeoutError("Simulated timeout AFTER downstream applied.")
        return receipt

    def lookup(self, idempotency_key: str) -> DeliveryReceipt | None:
        return self._applied.get(idempotency_key)


class ShadowDmsAdapter:
    """Read-only overlay sink (pilot stage P3): records intents, never writes to a DMS.

    With ``PRAVEX_ENABLE_DMS_WRITEBACK=false`` the outbox still drains, so operators can see
    exactly what PRAVEX *would* have written, with idempotent receipts per intent.
    """

    def __init__(self) -> None:
        self._receipts: dict[str, DeliveryReceipt] = {}

    def deliver(self, action_type: str, payload: dict[str, Any], idempotency_key: str) -> DeliveryReceipt:
        receipt = self._receipts.get(idempotency_key)
        if receipt is None:
            receipt = DeliveryReceipt(idempotency_key, f"SHADOW-{len(self._receipts) + 1:06d}", "SHADOW_RECORDED")
            self._receipts[idempotency_key] = receipt
        return receipt

    def lookup(self, idempotency_key: str) -> DeliveryReceipt | None:
        return self._receipts.get(idempotency_key)


class SimulatedDmsFeed:
    """Read-only DMS adapter for the simulated P3 pilot: one generated working day per call.

    Implements ``DmsReadAdapter``. A real integration replaces this class only; the kernel,
    planner and ledger are unchanged.
    """

    def __init__(self, archetype_by_rooftop: dict[str, str], *, base_seed: int = 50_000) -> None:
        self.archetype_by_rooftop = archetype_by_rooftop
        self.base_seed = base_seed
        self.day = 0

    def fetch_snapshot(self, tenant_id: str, rooftop_id: str) -> Any:
        from pravex.sim.generator import generate_scenario

        idx = sorted(self.archetype_by_rooftop).index(rooftop_id)
        sc = generate_scenario(self.base_seed + self.day * 97 + idx * 7, self.archetype_by_rooftop[rooftop_id], tenant_id=tenant_id, rooftop_id=rooftop_id)
        return sc.snapshot

    def fetch_events(self, tenant_id: str, rooftop_id: str, since_cursor: str | None = None) -> list[Any]:
        return []

    def advance_day(self) -> None:
        self.day += 1
