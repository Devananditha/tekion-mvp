"""Latency harness measuring C1-C7 verify, heuristic, and CP-SAT p95."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.conftest import make_canonical_snapshot

from pravex.agents.sdk import ProposalBuilder
from pravex.domain.proposals import Action, ActionType
from pravex.planning.cpsat import solve_lexicographic_cpsat
from pravex.planning.heuristic import plan_heuristic
from pravex.verify.constraints import IndependentVerifier


def p95(vals: list[float]) -> float:
    s = sorted(vals)
    return round(s[min(len(s) - 1, int(0.95 * len(s)))], 2)


def main() -> None:
    snap = make_canonical_snapshot()
    v = IndependentVerifier()
    p = ProposalBuilder(snap, "agent-perf").build(
        idempotency_key="perf-1", read_keys=["part:FLT-009"], actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-101", part_id="FLT-009", qty=1)]
    )
    v_ms = [v.verify(p, snap).duration_ms for _ in range(30)]
    h_ms, cp_ms = [], []
    for _ in range(15):
        t0 = time.perf_counter()
        plan_heuristic(snap, strategy="slack", part_eta_override={"SOL-221": 810})
        h_ms.append((time.perf_counter() - t0) * 1000.0)
    for _ in range(10):
        t0 = time.perf_counter()
        solve_lexicographic_cpsat(snap, part_eta_override={"SOL-221": 810}, time_limit_s=0.5)
        cp_ms.append((time.perf_counter() - t0) * 1000.0)
    print(f"Verify p95: {p95(v_ms)} ms | Heuristic p95: {p95(h_ms)} ms | CP-SAT p95: {p95(cp_ms)} ms")


if __name__ == "__main__":
    main()
