"""Agent Arena: several agents act on the same rooftop at once; the Promise Kernel lets exactly the safe,
fresh proposals through.

It runs on a private sandbox copy of the rooftop's current state (a throwaway SQLite kernel), so the
live state is never touched. Each round uses the real kernel, verifier and audit chain:

  1. an unreliable agent invents a part that does not exist        -> verifier rejects, zero writes
  2. the same agent double-books one bay with two jobs                -> verifier rejects, zero writes
  3. two honest agents race for the last unit of the same part        -> one commits, the other is STALE
  4. the stale agent re-reads fresh state and tries again             -> verified against the new truth
  5. the audit chain of the sandbox is verified end to end
"""

from __future__ import annotations

import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pravex.agents.reference_agents import AdversarialDemoAgent
from pravex.agents.sdk import ProposalBuilder
from pravex.domain.models import OperationState, Principal, Role, RooftopSnapshot
from pravex.domain.proposals import Action, ActionType, ApprovalInput, Proposal
from pravex.kernel.audit import verify_audit_chain
from pravex.kernel.commit import PromiseKernel
from pravex.state.db import Database
from pravex.state.read import ReadRepository


def _agent(sub: str, snap: RooftopSnapshot) -> Principal:
    return Principal(sub=sub, role=Role.AGENT, tenant_id=snap.tenant_id, rooftop_id=snap.rooftop_id)


def _pick_contest(snap: RooftopSnapshot) -> tuple[str, str, str, int] | None:
    """A part with spare stock (on hand, minus reservations, minus what open jobs already need) and two
    repair orders with open work. Each agent asks for all the spare units, so only one can have them."""
    demand: dict[str, int] = {}
    users: dict[str, list[str]] = {}
    for o in snap.operations:
        if o.state not in (OperationState.COMPLETED, OperationState.CANCELLED):
            for r in o.required_parts:
                demand[r.part_id] = demand.get(r.part_id, 0) + r.qty
                if o.state == OperationState.PENDING and o.ro_id not in users.setdefault(r.part_id, []):
                    users[r.part_id].append(o.ro_id)
    pending_ros = sorted({o.ro_id for o in snap.operations if o.state == OperationState.PENDING})
    spare = sorted(
        ((p.qty_on_hand - p.qty_reserved - demand.get(p.part_id, 0), p.part_id) for p in snap.parts if p.fitment_verified and p.quote_fresh),
        key=lambda x: (-len(users.get(x[1], [])), x[0], x[1]),
    )
    for qty, pid in spare:
        if qty < 1:
            continue
        ros = users.get(pid, []) + [r for r in pending_ros if r not in users.get(pid, [])]
        if len(ros) >= 2:
            return pid, ros[0], ros[1], min(qty, 10)
    return None


def run_arena(snap: RooftopSnapshot, manager: Principal) -> dict[str, Any]:
    t_start = time.perf_counter()
    rounds: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        db = Database(f"sqlite:///{Path(td) / 'arena.db'}")
        repo = ReadRepository(db)
        kernel = PromiseKernel(db, repo)
        kernel.seed_rooftop(snap)

        def approve_commit(p: Proposal) -> Any:
            appr = ApprovalInput(
                actor_id=manager.sub, actor_role=manager.role.value, reason="Agent Arena", proposal_hash=p.proposal_hash(), approved_at=datetime.now(UTC)
            )
            return kernel.commit(p.proposal_id, appr, manager)

        bad = AdversarialDemoAgent()
        p1 = bad.propose_hallucinated_part(snap, "arena-hallucination")
        _, rep1 = kernel.submit_proposal(p1, _agent(bad.agent_id, snap))
        rounds.append(
            {
                "round": 1,
                "title": "An unreliable agent invents a part",
                "agent": bad.agent_id,
                "attempt": "Hold part HALLUCINATED-999 for a job",
                "outcome": "REJECTED" if not rep1.ok else "ACCEPTED",
                "checks_failed": sorted({v.constraint_id for v in rep1.violations}),
                "detail": rep1.violations[0].message if rep1.violations else "",
                "state_changed": False,
            }
        )

        p2 = bad.propose_bay_double_booking(snap, "arena-double-booking")
        _, rep2 = kernel.submit_proposal(p2, _agent(bad.agent_id, snap))
        rounds.append(
            {
                "round": 2,
                "title": "The same agent double-books one bay",
                "agent": bad.agent_id,
                "attempt": "Put two jobs in the same bay at the same time",
                "outcome": "REJECTED" if not rep2.ok else "ACCEPTED",
                "checks_failed": sorted({v.constraint_id for v in rep2.violations}),
                "detail": rep2.violations[0].message if rep2.violations else "",
                "state_changed": False,
            }
        )

        contest = _pick_contest(snap)
        if contest is not None:
            part_id, ro_a, ro_b, qty = contest
            pa = ProposalBuilder(snap, "agent-recovery-planner").build(
                idempotency_key="arena-A",
                read_keys=[f"part:{part_id}"],
                actions=[Action(action_type=ActionType.HOLD_PART, ro_id=ro_a, part_id=part_id, qty=qty)],
            )
            pb = ProposalBuilder(snap, "agent-parts-desk").build(
                idempotency_key="arena-B",
                read_keys=[f"part:{part_id}"],
                actions=[Action(action_type=ActionType.HOLD_PART, ro_id=ro_b, part_id=part_id, qty=qty)],
            )
            sa, _ = kernel.submit_proposal(pa, _agent("agent-recovery-planner", snap))
            sb, _ = kernel.submit_proposal(pb, _agent("agent-parts-desk", snap))
            v0 = repo.get_snapshot(snap.tenant_id, snap.rooftop_id).state_version
            with ThreadPoolExecutor(max_workers=2) as pool:
                ra, rb = list(pool.map(approve_commit, [sa, sb]))
            results = {"agent-recovery-planner": ra, "agent-parts-desk": rb}
            winner = next((k for k, r in results.items() if r.status.value == "COMMITTED"), None)
            loser = next((k for k, r in results.items() if r.status.value != "COMMITTED"), None)
            v1 = repo.get_snapshot(snap.tenant_id, snap.rooftop_id).state_version
            rounds.append(
                {
                    "round": 3,
                    "title": "Two agents race for the same part",
                    "agent": "agent-recovery-planner vs agent-parts-desk",
                    "attempt": f"Both claim the {qty} spare unit(s) of {part_id} (for {ro_a} and {ro_b}), read at state v{v0}",
                    "outcome": f"{winner} COMMITTED; {loser} {results[loser].status.value if loser else '-'}",
                    "http": {k: r.http_status for k, r in results.items()},
                    "detail": (results[loser].message if loser else ""),
                    "state_changed": True,
                    "state_version": {"before": v0, "after": v1},
                }
            )
            if loser is not None:
                fresh = repo.get_snapshot(snap.tenant_id, snap.rooftop_id)
                ro_l = ro_b if loser == "agent-parts-desk" else ro_a
                pr = ProposalBuilder(fresh, loser).build(
                    idempotency_key="arena-retry",
                    read_keys=[f"part:{part_id}"],
                    actions=[Action(action_type=ActionType.HOLD_PART, ro_id=ro_l, part_id=part_id, qty=qty)],
                )
                _, rep4 = kernel.submit_proposal(pr, _agent(loser, fresh))
                rounds.append(
                    {
                        "round": 4,
                        "title": "The stale agent re-reads and tries again",
                        "agent": loser,
                        "attempt": f"Same hold, re-read at state v{fresh.state_version}",
                        "outcome": "REJECTED" if not rep4.ok else "VERIFIED",
                        "checks_failed": sorted({v.constraint_id for v in rep4.violations}),
                        "detail": rep4.violations[0].message if rep4.violations else "Fresh read passes every check.",
                        "state_changed": False,
                    }
                )

        rows = repo.list_audit_rows(snap.tenant_id, snap.rooftop_id)
        ok, broken = verify_audit_chain(rows)
        kinds: dict[str, int] = {}
        for r in rows:
            kinds[str(r["kind"])] = kinds.get(str(r["kind"]), 0) + 1
    return {
        "sandbox": "private copy of the current rooftop state; the live state is never changed",
        "source_state_version": snap.state_version,
        "rounds": rounds,
        "audit": {"ok": ok, "rows": len(rows), "first_broken_seq": broken, "by_kind": kinds},
        "elapsed_ms": round((time.perf_counter() - t_start) * 1000.0, 1),
    }
