"""Typed, allow-listed proposal contract, verification report, and commit results."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import Field

from pravex.domain.models import StrictModel


class ActionType(str, Enum):
    RESCHEDULE_OPERATION = "RESCHEDULE_OPERATION"
    HOLD_PART = "HOLD_PART"
    SELECT_SUPPLIER_OFFER = "SELECT_SUPPLIER_OFFER"
    UPDATE_PROMISE_DRAFT = "UPDATE_PROMISE_DRAFT"
    AUTHORISE_VEHICLE_MOVE = "AUTHORISE_VEHICLE_MOVE"
    DEFER_OPERATION = "DEFER_OPERATION"


class ProposalStatus(str, Enum):
    DRAFT = "DRAFT"
    VERIFIED = "VERIFIED"
    APPROVED = "APPROVED"
    COMMITTED = "COMMITTED"
    REJECTED = "REJECTED"
    STALE = "STALE"
    EXPIRED = "EXPIRED"


class CommitStatus(str, Enum):
    COMMITTED = "COMMITTED"
    ALREADY_COMMITTED = "ALREADY_COMMITTED"
    VERIFIER_REJECTED = "VERIFIER_REJECTED"
    POLICY_DENIED = "POLICY_DENIED"
    STALE_READ_SET = "STALE_READ_SET"
    EXPIRED = "EXPIRED"
    SCOPE_MISMATCH = "SCOPE_MISMATCH"


class OutboxStatus(str, Enum):
    PENDING = "PENDING"
    SENDING = "SENDING"
    SENT = "SENT"
    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"
    DEAD_LETTER = "DEAD_LETTER"


class ReadSetEntry(StrictModel):
    entity_key: str = Field(min_length=3, max_length=128)
    version: int = Field(ge=1)


class Action(StrictModel):
    action_type: ActionType
    ro_id: str | None = Field(default=None, max_length=64)
    op_id: str | None = Field(default=None, max_length=64)
    bay_id: str | None = Field(default=None, max_length=64)
    tech_id: str | None = Field(default=None, max_length=64)
    start_min: int | None = Field(default=None, ge=0, le=100_000)
    end_min: int | None = Field(default=None, ge=0, le=100_000)
    part_id: str | None = Field(default=None, max_length=64)
    qty: int | None = Field(default=None, ge=1, le=500)
    offer_id: str | None = Field(default=None, max_length=64)
    revised_promise_min: int | None = Field(default=None, ge=0, le=100_000)
    incremental_cost_usd: float = Field(default=0.0, ge=0.0, le=50_000.0)


class Proposal(StrictModel):
    proposal_id: UUID
    tenant_id: str = Field(min_length=1, max_length=64)
    rooftop_id: str = Field(min_length=1, max_length=64)
    proposer_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=128)
    policy_version: str = Field(default="1.0.0", max_length=32)
    source_event_ids: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    read_set: tuple[ReadSetEntry, ...] = Field(min_length=1, max_length=5000)
    actions: tuple[Action, ...] = Field(min_length=1, max_length=2500)
    expires_at: datetime
    status: ProposalStatus = ProposalStatus.DRAFT
    solver_status: str | None = Field(default=None, max_length=32)

    def write_keys(self) -> set[str]:
        """Entity keys whose version the kernel bumps when this proposal commits.

        Every one of them must appear in the read-set, otherwise optimistic concurrency
        cannot detect a concurrent change to an entity this proposal overwrites.
        """
        keys: set[str] = set()
        for a in self.actions:
            if a.action_type == ActionType.DEFER_OPERATION:
                keys.add(f"op:{a.op_id}")
            elif a.action_type == ActionType.RESCHEDULE_OPERATION:
                keys.add(f"op:{a.op_id}")
                if a.bay_id:
                    keys.add(f"bay:{a.bay_id}")
                if a.tech_id:
                    keys.add(f"tech:{a.tech_id}")
            elif a.action_type in (ActionType.HOLD_PART, ActionType.SELECT_SUPPLIER_OFFER):
                keys.add(f"part:{a.part_id}")
            elif a.action_type in (ActionType.UPDATE_PROMISE_DRAFT, ActionType.AUTHORISE_VEHICLE_MOVE):
                keys.add(f"ro:{a.ro_id}")
        return keys

    def contract_errors(self) -> list[str]:
        """Static contract checks that need no state: required target ids and write-set coverage."""
        errors: list[str] = []
        required: dict[ActionType, tuple[str, ...]] = {
            ActionType.RESCHEDULE_OPERATION: ("op_id", "start_min", "end_min", "bay_id", "tech_id"),
            ActionType.HOLD_PART: ("part_id",),
            ActionType.SELECT_SUPPLIER_OFFER: ("offer_id", "part_id"),
            ActionType.UPDATE_PROMISE_DRAFT: ("ro_id", "revised_promise_min"),
            ActionType.AUTHORISE_VEHICLE_MOVE: ("ro_id",),
            ActionType.DEFER_OPERATION: ("op_id",),
        }
        for idx, a in enumerate(self.actions):
            missing = [f for f in required[a.action_type] if getattr(a, f) is None]
            if missing:
                errors.append(f"action[{idx}] {a.action_type.value} missing {', '.join(missing)}")
        read_keys = {e.entity_key for e in self.read_set}
        uncovered = sorted(self.write_keys() - read_keys)
        if uncovered:
            errors.append(f"write-set not covered by read-set: {', '.join(uncovered)}")
        return errors

    def read_set_hash(self) -> str:
        items = sorted((e.entity_key, e.version) for e in self.read_set)
        return hashlib.sha256(json.dumps(items).encode("utf-8")).hexdigest()

    def proposal_hash(self) -> str:
        payload = {
            "proposal_id": str(self.proposal_id),
            "tenant_id": self.tenant_id,
            "rooftop_id": self.rooftop_id,
            "actions": [a.model_dump(mode="json") for a in self.actions],
            "read_set_hash": self.read_set_hash(),
            "policy_version": self.policy_version,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


class ApprovalInput(StrictModel):
    actor_id: str = Field(min_length=1, max_length=128)
    actor_role: str = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=3, max_length=5000)
    proposal_hash: str = Field(min_length=64, max_length=64)
    approved_at: datetime


class Violation(StrictModel):
    constraint_id: str = Field(pattern=r"^C[1-7]$")
    entity_ids: tuple[str, ...]
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class VerificationReport(StrictModel):
    ok: bool
    violations: tuple[Violation, ...] = Field(default_factory=tuple)
    checked_snapshot_hash: str
    verifier_version: str = "1.0.0"
    duration_ms: float = Field(ge=0.0)


class CommitResult(StrictModel):
    status: CommitStatus
    http_status: int
    proposal_id: UUID
    new_state_version: int | None = None
    outbox_ids: tuple[UUID, ...] = Field(default_factory=tuple)
    violations: tuple[Violation, ...] = Field(default_factory=tuple)
    stale_entities: tuple[str, ...] = Field(default_factory=tuple)
    message: str = ""
