"""Pure canonical domain entities with strict Pydantic v2 bounds."""

from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Role(str, Enum):
    VIEWER = "viewer"
    CUSTOMER = "customer"  # a vehicle owner, scoped to one vehicle and to /api/v1/cabin only
    AGENT = "agent"
    SERVICE_MANAGER = "service_manager"
    GROUP_OPS = "group_ops"
    ADMIN = "admin"


class AutonomyLevel(str, Enum):
    A0 = "A0"
    A1 = "A1"
    A2 = "A2"
    A3 = "A3"


class ReadinessState(str, Enum):
    UNKNOWN = "UNKNOWN"
    BLOCKED = "BLOCKED"
    AT_RISK = "AT_RISK"
    READY = "READY"


class OperationState(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class VehiclePhysicalState(str, Enum):
    UNKNOWN = "UNKNOWN"
    MOBILE = "MOBILE"
    IMMOBILISED = "IMMOBILISED"


class Principal(StrictModel):
    sub: str = Field(min_length=1, max_length=128)
    role: Role
    tenant_id: str = Field(min_length=1, max_length=64)
    rooftop_id: str = Field(min_length=1, max_length=64)
    spend_limit_usd: float = Field(default=500.0, ge=0.0, le=100_000.0)
    vehicle_scope: str | None = Field(default=None, max_length=64)  # required for, and only meaningful to, CUSTOMER


class OperatingCalendar(StrictModel):
    open_min: int = Field(ge=0, le=1440)
    close_min: int = Field(ge=1, le=1440)
    tick_minutes: int = Field(default=5, ge=1, le=60)
    overtime_approved: bool = False
    overtime_close_min: int = Field(default=1200, ge=0, le=1440)
    overtime_usd_per_min: float = Field(default=2.0, ge=0.0)
    version: int = Field(default=1, ge=1)


class Technician(StrictModel):
    tech_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    skills: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    certifications: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    cert_valid_until_min: int = Field(default=1440, ge=0, le=100_000)
    available_from: int = Field(default=480, ge=0, le=1440)
    available_to: int = Field(default=1080, ge=0, le=1440)
    version: int = Field(default=1, ge=1)


class Bay(StrictModel):
    bay_id: str = Field(min_length=1, max_length=64)
    bay_type: str = Field(min_length=1, max_length=64)
    capabilities: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    max_lift_kg: int = Field(default=4000, ge=500, le=25000)
    online: bool = True
    version: int = Field(default=1, ge=1)


class PartInventory(StrictModel):
    part_id: str = Field(min_length=1, max_length=64)
    qty_on_hand: int = Field(ge=0, le=10_000)
    qty_reserved: int = Field(default=0, ge=0, le=10_000)
    fitment_verified: bool = True
    ready_at_min: int = Field(default=480, ge=0, le=100_000)
    quote_fresh: bool = True
    version: int = Field(default=1, ge=1)


class PartRequirement(StrictModel):
    part_id: str = Field(min_length=1, max_length=64)
    qty: int = Field(ge=1, le=500)
    fitment_verified: bool = True
    eta_p50_min: int | None = Field(default=None, ge=0, le=100_000)
    eta_p90_min: int | None = Field(default=None, ge=0, le=100_000)
    quote_fresh: bool = True


class SupplierOffer(StrictModel):
    offer_id: str = Field(min_length=1, max_length=64)
    supplier_id: str = Field(min_length=1, max_length=64)
    part_id: str = Field(min_length=1, max_length=64)
    qty_available: int = Field(ge=0, le=10_000)
    fitment_verified: bool = True
    quote_fresh: bool = True
    geo_reachable: bool = True
    receiving_feasible: bool = True
    unit_price_usd: float = Field(ge=0.0, le=100_000.0)
    freight_usd: float = Field(ge=0.0, le=50_000.0)
    eta_p50_min: int = Field(ge=0, le=100_000)
    eta_p90_min: int = Field(ge=0, le=100_000)
    version: int = Field(default=1, ge=1)


MappingState = Literal["EXACT_PART", "EXACT_ASSEMBLY", "SUBSYSTEM_ONLY", "UNRESOLVED"]


class Operation(StrictModel):
    op_id: str = Field(min_length=1, max_length=64)
    ro_id: str = Field(min_length=1, max_length=64)
    duration_min: int = Field(ge=1, le=1440)
    required_skill: str = Field(min_length=1, max_length=64)
    required_cert: str | None = Field(default=None, max_length=64)
    required_bay_capability: str = Field(default="general", max_length=64)
    vehicle_weight_kg: int = Field(default=1800, ge=500, le=25000)
    start_min: int | None = Field(default=None, ge=0, le=100_000)
    end_min: int | None = Field(default=None, ge=0, le=100_000)
    bay_id: str | None = Field(default=None, max_length=64)
    tech_id: str | None = Field(default=None, max_length=64)
    state: OperationState = OperationState.PENDING
    depends_on: tuple[str, ...] = Field(default_factory=tuple, max_length=16)
    required_parts: tuple[PartRequirement, ...] = Field(default_factory=tuple, max_length=16)
    # Repair semantics (blueprint s10/s11): correction text, technician finding, operation code and the
    # recorded binding to vehicle components. Free text never decides a component; the binding does.
    operation_code: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=240)
    finding: str | None = Field(default=None, max_length=240)
    component_ids: tuple[str, ...] = Field(default_factory=tuple, max_length=8)
    mapping_state: MappingState = "UNRESOLVED"
    mapping_system: str | None = Field(default=None, max_length=64)
    mapping_evidence: str | None = Field(default=None, max_length=240)
    version: int = Field(default=1, ge=1)


class RepairOrder(StrictModel):
    ro_id: str = Field(min_length=1, max_length=64)
    vehicle_token: str = Field(min_length=1, max_length=128)
    promise_min: int = Field(ge=0, le=100_000)
    status: str = Field(default="OPEN", max_length=32)
    priority: int = Field(default=1, ge=1, le=10)
    gross_contribution_usd: float = Field(default=200.0, ge=0.0, le=50_000.0)
    lateness_penalty_usd_per_min: float = Field(default=2.5, ge=0.0, le=500.0)
    vehicle_state: VehiclePhysicalState = VehiclePhysicalState.MOBILE
    immobilised_bay_id: str | None = Field(default=None, max_length=64)
    telemetry_fresh: bool = True
    concern: str | None = Field(default=None, max_length=240)
    vehicle_asset_id: str | None = Field(default=None, max_length=64)
    vehicle_label: str | None = Field(default=None, max_length=96)
    version: int = Field(default=1, ge=1)


class RooftopSnapshot(StrictModel):
    tenant_id: str = Field(min_length=1, max_length=64)
    rooftop_id: str = Field(min_length=1, max_length=64)
    state_version: int = Field(ge=1)
    now_min: int = Field(default=480, ge=0, le=100_000)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    calendar: OperatingCalendar
    bays: tuple[Bay, ...] = Field(default_factory=tuple, max_length=200)
    technicians: tuple[Technician, ...] = Field(default_factory=tuple, max_length=500)
    parts: tuple[PartInventory, ...] = Field(default_factory=tuple, max_length=2000)
    repair_orders: tuple[RepairOrder, ...] = Field(default_factory=tuple, max_length=2000)
    operations: tuple[Operation, ...] = Field(default_factory=tuple, max_length=5000)
    supplier_offers: tuple[SupplierOffer, ...] = Field(default_factory=tuple, max_length=2000)
    evidence_label: Literal["SYNTHETIC"] = "SYNTHETIC"

    def snapshot_hash(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def entity_versions(self) -> dict[str, int]:
        versions: dict[str, int] = {"calendar:main": self.calendar.version}
        for b in self.bays:
            versions[f"bay:{b.bay_id}"] = b.version
        for t in self.technicians:
            versions[f"tech:{t.tech_id}"] = t.version
        for p in self.parts:
            versions[f"part:{p.part_id}"] = p.version
        for r in self.repair_orders:
            versions[f"ro:{r.ro_id}"] = r.version
        for o in self.operations:
            versions[f"op:{o.op_id}"] = o.version
        return versions
