"""Table-driven proposal lifecycle state machine."""

from __future__ import annotations

from pravex.domain.errors import IllegalTransitionError
from pravex.domain.proposals import Proposal, ProposalStatus

ALLOWED_TRANSITIONS: dict[ProposalStatus, set[ProposalStatus]] = {
    ProposalStatus.DRAFT: {ProposalStatus.VERIFIED, ProposalStatus.REJECTED, ProposalStatus.EXPIRED},
    ProposalStatus.VERIFIED: {ProposalStatus.APPROVED, ProposalStatus.REJECTED, ProposalStatus.EXPIRED, ProposalStatus.STALE},
    ProposalStatus.APPROVED: {ProposalStatus.COMMITTED, ProposalStatus.STALE, ProposalStatus.EXPIRED},
}


def transition(proposal: Proposal, new_status: ProposalStatus) -> Proposal:
    if new_status not in ALLOWED_TRANSITIONS.get(proposal.status, set()):
        raise IllegalTransitionError(f"Illegal transition: {proposal.status.value} -> {new_status.value}")
    return proposal.model_copy(update={"status": new_status})
