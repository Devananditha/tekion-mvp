"""Typed Proposal SDK."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pravex.domain.models import RooftopSnapshot
from pravex.domain.proposals import Action, Proposal, ReadSetEntry


class ProposalBuilder:
    def __init__(self, snapshot: RooftopSnapshot, proposer_id: str, policy_version: str = "1.0.0") -> None:
        self.snapshot = snapshot
        self.proposer_id = proposer_id
        self.policy_version = policy_version
        self._versions = snapshot.entity_versions()

    def build(
        self,
        *,
        idempotency_key: str,
        read_keys: list[str],
        actions: list[Action],
        expires_in_s: int = 900,
        source_event_ids: tuple[str, ...] = (),
        solver_status: str | None = None,
    ) -> Proposal:
        read_set = tuple(ReadSetEntry(entity_key=k, version=self._versions.get(k, 1)) for k in sorted(set(read_keys)))
        return Proposal(
            proposal_id=uuid4(),
            tenant_id=self.snapshot.tenant_id,
            rooftop_id=self.snapshot.rooftop_id,
            proposer_id=self.proposer_id,
            idempotency_key=idempotency_key,
            policy_version=self.policy_version,
            source_event_ids=source_event_ids,
            read_set=read_set,
            actions=tuple(actions),
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in_s),
            solver_status=solver_status,
        )
