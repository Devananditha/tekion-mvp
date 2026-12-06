"""<60s Live Agent Arena & Adversarial Rejection Transcript."""

from __future__ import annotations

import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.conftest import make_agent_principal, make_canonical_snapshot, make_manager_principal

from pravex.agents.reference_agents import AdversarialDemoAgent
from pravex.agents.sdk import ProposalBuilder
from pravex.domain.proposals import Action, ActionType, ApprovalInput
from pravex.kernel.audit import verify_audit_chain
from pravex.kernel.commit import PromiseKernel
from pravex.state.db import Database
from pravex.state.read import ReadRepository


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        db = Database(f"sqlite:///{Path(td) / 'demo.db'}")
        read_repo = ReadRepository(db)
        kernel = PromiseKernel(db, read_repo)
        snap = make_canonical_snapshot(state_version=42)
        kernel.seed_rooftop(snap)
        mgr = make_manager_principal("mgr-demo")

        print("=== PRAVEX LIVE AGENT ARENA DEMO (SYNTHETIC DATA) ===")
        bad_prop = AdversarialDemoAgent().propose_hallucinated_part(snap, "demo-hallucination")
        _, bad_rep = kernel.submit_proposal(bad_prop, make_agent_principal("agent-unreliable-llm"))
        print(f"[1] Adversarial LLM Agent hallucinated part -> ok={bad_rep.ok}, violations={[v.constraint_id for v in bad_rep.violations]}")

        p_a = ProposalBuilder(snap, "agent-A").build(
            idempotency_key="demo-A", read_keys=["part:FLT-009"], actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-101", part_id="FLT-009", qty=1)]
        )
        p_b = ProposalBuilder(snap, "agent-B").build(
            idempotency_key="demo-B", read_keys=["part:FLT-009"], actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-102", part_id="FLT-009", qty=1)]
        )
        s_a, _ = kernel.submit_proposal(p_a, make_agent_principal("agent-A"))
        s_b, _ = kernel.submit_proposal(p_b, make_agent_principal("agent-B"))

        def commit_one(p):
            appr = ApprovalInput(
                actor_id=mgr.sub, actor_role=mgr.role.value, reason="Arena race", proposal_hash=p.proposal_hash(), approved_at=datetime.now(UTC)
            )
            return kernel.commit(p.proposal_id, appr, mgr)

        with ThreadPoolExecutor(max_workers=2) as pool:
            r_a, r_b = list(pool.map(commit_one, [s_a, s_b]))

        print(f"[2] Agent A result: HTTP {r_a.http_status} {r_a.status.value} (outbox={len(r_a.outbox_ids)})")
        print(f"[3] Agent B result: HTTP {r_b.http_status} {r_b.status.value} (outbox={len(r_b.outbox_ids)})")
        rows = read_repo.list_audit_rows("tenant-demo", "roof-demo")
        ok, _ = verify_audit_chain(rows)
        print(
            f"[4] Hash-chained audit verified: ok={ok}, rows={len(rows)}, live_state_version={read_repo.get_snapshot('tenant-demo', 'roof-demo').state_version}"
        )


if __name__ == "__main__":
    main()
