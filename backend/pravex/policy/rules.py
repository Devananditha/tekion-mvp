"""RBAC matrix, separation of duties, spend caps, and A0-A3 autonomy gates."""

from __future__ import annotations

from pravex.domain.errors import PolicyDeniedError
from pravex.domain.models import AutonomyLevel, Principal, Role
from pravex.domain.proposals import ActionType, ApprovalInput, Proposal

AUTONOMY_TABLE: dict[tuple[ActionType, AutonomyLevel], float | None] = {
    (ActionType.HOLD_PART, AutonomyLevel.A2): None,
    (ActionType.HOLD_PART, AutonomyLevel.A3): 150.0,
    (ActionType.RESCHEDULE_OPERATION, AutonomyLevel.A2): None,
    (ActionType.RESCHEDULE_OPERATION, AutonomyLevel.A3): 100.0,
    (ActionType.SELECT_SUPPLIER_OFFER, AutonomyLevel.A2): None,
    (ActionType.SELECT_SUPPLIER_OFFER, AutonomyLevel.A3): 100.0,
    (ActionType.UPDATE_PROMISE_DRAFT, AutonomyLevel.A2): None,
    (ActionType.UPDATE_PROMISE_DRAFT, AutonomyLevel.A3): None,
    (ActionType.AUTHORISE_VEHICLE_MOVE, AutonomyLevel.A2): None,
    (ActionType.AUTHORISE_VEHICLE_MOVE, AutonomyLevel.A3): None,
    (ActionType.DEFER_OPERATION, AutonomyLevel.A2): None,
    (ActionType.DEFER_OPERATION, AutonomyLevel.A3): None,
}
APPROVER_ROLES: set[Role] = {Role.SERVICE_MANAGER}
PROPOSER_ROLES: set[Role] = {Role.AGENT, Role.SERVICE_MANAGER}


class PolicyEngine:
    def __init__(self, autonomy_level: AutonomyLevel = AutonomyLevel.A2, a3_enabled: bool = False) -> None:
        self.autonomy_level = autonomy_level
        self.a3_enabled = a3_enabled

    def check_can_propose(self, actor: Principal) -> None:
        if actor.role not in PROPOSER_ROLES:
            raise PolicyDeniedError(f"Role '{actor.role.value}' cannot submit proposals.", {"role": actor.role.value})

    def authorise(self, proposal: Proposal, approval: ApprovalInput | None, actor: Principal) -> None:
        if self.autonomy_level in (AutonomyLevel.A0, AutonomyLevel.A1):
            raise PolicyDeniedError(f"Commits disabled at autonomy level {self.autonomy_level.value}.")
        total_spend = sum(a.incremental_cost_usd for a in proposal.actions)
        if approval is None:
            if not (self.a3_enabled and self.autonomy_level == AutonomyLevel.A3):
                raise PolicyDeniedError("Human approval is required at A2.")
            for action in proposal.actions:
                cap = AUTONOMY_TABLE.get((action.action_type, AutonomyLevel.A3))
                if cap is None or total_spend > cap:
                    raise PolicyDeniedError(f"Action '{action.action_type.value}' exceeds A3 bounded autonomy.")
            return
        if approval.actor_id != actor.sub or approval.actor_role != actor.role.value:
            raise PolicyDeniedError(
                "Approval identity must match the authenticated principal.",
                {"claimed_actor": approval.actor_id, "authenticated_actor": actor.sub},
            )
        if actor.role not in APPROVER_ROLES:
            raise PolicyDeniedError(f"Role '{actor.role.value}' cannot approve A2 commits.")
        if actor.sub == proposal.proposer_id or approval.actor_id == proposal.proposer_id:
            raise PolicyDeniedError("Separation of duties violation: proposer cannot approve its own proposal.")
        if approval.proposal_hash != proposal.proposal_hash():
            raise PolicyDeniedError("Approval is bound to a different proposal_hash.")
        if total_spend > actor.spend_limit_usd:
            raise PolicyDeniedError("Proposal spend exceeds approver spend limit.")
