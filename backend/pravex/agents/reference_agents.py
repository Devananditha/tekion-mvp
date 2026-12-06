"""DeterministicPlannerAgent and AdversarialDemoAgent."""

from __future__ import annotations

from pravex.agents.sdk import ProposalBuilder
from pravex.domain.models import Operation, RooftopSnapshot
from pravex.domain.proposals import Action, ActionType, Proposal
from pravex.planning.cpsat import solve_lexicographic_cpsat
from pravex.planning.heuristic import plan_heuristic
from pravex.planning.hybrid import SourcingOption
from pravex.planning.sourcing import evaluate_supplier_offers


class DeterministicPlannerAgent:
    def __init__(self, agent_id: str = "agent-planner-det") -> None:
        self.agent_id = agent_id

    def propose_recovery(self, snapshot: RooftopSnapshot, *, disrupted_part_id: str | None = None, idempotency_key: str) -> Proposal | None:
        selected_offer_id: str | None = None
        eta_override: dict[str, int] = {}
        freight_cost = 0.0
        if disrupted_part_id:
            eligible, _ = evaluate_supplier_offers(snapshot, disrupted_part_id, required_qty=1)
            if eligible:
                selected_offer_id = eligible[0].offer_id
                offer = next(o for o in snapshot.supplier_offers if o.offer_id == selected_offer_id)
                eta_override[disrupted_part_id] = offer.eta_p90_min
                freight_cost = offer.freight_usd
        ok_h, h_ops = plan_heuristic(snapshot, strategy="slack", part_eta_override=eta_override)
        cp_res = solve_lexicographic_cpsat(snapshot, part_eta_override=eta_override, sourcing_cost_usd=freight_cost, warm_start_ops=h_ops if ok_h else None)
        ops = cp_res.scheduled_ops if cp_res.feasible else (h_ops if ok_h else [])
        if not ops:
            return None
        actions: list[Action] = []
        read_keys: list[str] = ["calendar:main"]
        if selected_offer_id:
            actions.append(
                Action(
                    action_type=ActionType.SELECT_SUPPLIER_OFFER,
                    offer_id=selected_offer_id,
                    part_id=disrupted_part_id,
                    qty=1,
                    incremental_cost_usd=freight_cost,
                )
            )
            read_keys.append(f"part:{disrupted_part_id}")
        orig_by_id = {o.op_id: o for o in snapshot.operations}
        for op in ops:
            orig = orig_by_id.get(op.op_id)
            changed = orig is None or orig.start_min != op.start_min or orig.end_min != op.end_min or orig.bay_id != op.bay_id or orig.tech_id != op.tech_id
            if changed:
                actions.append(
                    Action(
                        action_type=ActionType.RESCHEDULE_OPERATION,
                        ro_id=op.ro_id,
                        op_id=op.op_id,
                        bay_id=op.bay_id,
                        tech_id=op.tech_id,
                        start_min=op.start_min,
                        end_min=op.end_min,
                    )
                )
                read_keys.extend([f"op:{op.op_id}", f"ro:{op.ro_id}"])
                if op.bay_id:
                    read_keys.append(f"bay:{op.bay_id}")
                if op.tech_id:
                    read_keys.append(f"tech:{op.tech_id}")
        if not actions:
            return None
        return ProposalBuilder(snapshot, proposer_id=self.agent_id).build(
            idempotency_key=idempotency_key,
            read_keys=read_keys,
            actions=actions,
            solver_status=cp_res.solver_status if cp_res.feasible else "HEURISTIC_FEASIBLE",
        )


class AdversarialDemoAgent:
    def __init__(self, agent_id: str = "agent-unreliable-llm") -> None:
        self.agent_id = agent_id

    def propose_hallucinated_part(self, snapshot: RooftopSnapshot, idempotency_key: str) -> Proposal:
        return ProposalBuilder(snapshot, proposer_id=self.agent_id).build(
            idempotency_key=idempotency_key,
            read_keys=["calendar:main", "part:HALLUCINATED-999"],
            actions=[Action(action_type=ActionType.HOLD_PART, part_id="HALLUCINATED-999", qty=1)],
        )

    def propose_bay_double_booking(self, snapshot: RooftopSnapshot, idempotency_key: str) -> Proposal:
        if len(snapshot.operations) < 2 or not snapshot.bays or not snapshot.technicians:
            return self.propose_hallucinated_part(snapshot, idempotency_key)
        op1, op2 = snapshot.operations[0], snapshot.operations[1]
        bay, tech = snapshot.bays[0], snapshot.technicians[0]
        return ProposalBuilder(snapshot, proposer_id=self.agent_id).build(
            idempotency_key=idempotency_key,
            read_keys=[f"op:{op1.op_id}", f"op:{op2.op_id}", f"bay:{bay.bay_id}", f"tech:{tech.tech_id}"],
            actions=[
                Action(
                    action_type=ActionType.RESCHEDULE_OPERATION,
                    op_id=op1.op_id,
                    bay_id=bay.bay_id,
                    tech_id=tech.tech_id,
                    start_min=540,
                    end_min=540 + op1.duration_min,
                ),
                Action(
                    action_type=ActionType.RESCHEDULE_OPERATION,
                    op_id=op2.op_id,
                    bay_id=bay.bay_id,
                    tech_id=tech.tech_id,
                    start_min=540,
                    end_min=540 + op2.duration_min,
                ),
            ],
        )


def build_recovery_proposal(
    snapshot: RooftopSnapshot,
    plan_ops: list[Operation],
    sourcing: dict[str, SourcingOption],
    *,
    proposer_id: str,
    idempotency_key: str,
    solver_status: str | None = None,
    source_event_ids: tuple[str, ...] = (),
) -> Proposal | None:
    """Translate a plan into the minimal typed action set plus an exact read-set."""
    actions: list[Action] = []
    read_keys: set[str] = {"calendar:main"}
    for pid, opt in sorted(sourcing.items()):
        if opt.offer_id is None:
            continue
        actions.append(Action(action_type=ActionType.SELECT_SUPPLIER_OFFER, offer_id=opt.offer_id, part_id=pid, qty=1, incremental_cost_usd=opt.freight_usd))
        read_keys.add(f"part:{pid}")
    orig = {o.op_id: o for o in snapshot.operations}
    for op in plan_ops:
        before = orig.get(op.op_id)
        if before is None or before.state.value != "PENDING":
            continue
        if op.start_min is None:
            if before.start_min is not None:
                actions.append(Action(action_type=ActionType.DEFER_OPERATION, ro_id=op.ro_id, op_id=op.op_id))
                read_keys.update({f"op:{op.op_id}", f"ro:{op.ro_id}"})
            continue
        if (before.start_min, before.end_min, before.bay_id, before.tech_id) != (op.start_min, op.end_min, op.bay_id, op.tech_id):
            actions.append(
                Action(
                    action_type=ActionType.RESCHEDULE_OPERATION,
                    ro_id=op.ro_id,
                    op_id=op.op_id,
                    bay_id=op.bay_id,
                    tech_id=op.tech_id,
                    start_min=op.start_min,
                    end_min=op.end_min,
                )
            )
            read_keys.update({f"op:{op.op_id}", f"ro:{op.ro_id}", f"bay:{op.bay_id}", f"tech:{op.tech_id}"})
    if not actions:
        return None
    return ProposalBuilder(snapshot, proposer_id=proposer_id).build(
        idempotency_key=idempotency_key,
        read_keys=sorted(read_keys),
        actions=actions,
        solver_status=solver_status,
        source_event_ids=source_event_ids,
    )


class HybridRecoveryAgent:
    """Reference agent: hybrid portfolio planner -> typed proposal. Holds no commit authority."""

    def __init__(self, agent_id: str = "agent-hybrid-planner") -> None:
        self.agent_id = agent_id

    def propose(
        self, snapshot: RooftopSnapshot, *, idempotency_key: str, budget_s: float = 2.0, weights: object | None = None, source_event_ids: tuple[str, ...] = ()
    ) -> tuple[Proposal | None, object]:
        from pravex.planning.economics import EconomicWeights
        from pravex.planning.hybrid import plan_hybrid

        w = weights if isinstance(weights, EconomicWeights) else EconomicWeights()
        result = plan_hybrid(snapshot, weights=w, budget_s=budget_s)
        prop = build_recovery_proposal(
            snapshot,
            result.best.ops,
            result.best.sourcing,
            proposer_id=self.agent_id,
            idempotency_key=idempotency_key,
            solver_status=result.best.method[:32],
            source_event_ids=source_event_ids,
        )
        return prop, result
