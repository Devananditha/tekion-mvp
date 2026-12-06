"""End-to-end 2,000-op curve & 200,000-op (100 DISTINCT rooftops x 2,000 ops) sequential + concurrent benchmark."""

from __future__ import annotations

import os
import platform
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.unit.test_scale_and_counterfactual import make_scale_snapshot

from pravex.agents.sdk import ProposalBuilder
from pravex.domain.proposals import Action, ActionType
from pravex.planning.heuristic import plan_heuristic
from pravex.verify.constraints import IndependentVerifier


def _run_one_rooftop(shard_idx: int) -> tuple[float, float, bool]:
    snap = make_scale_snapshot(2000).model_copy(
        update={"tenant_id": f"tenant-{shard_idx:03d}", "rooftop_id": f"roof-{shard_idx:03d}", "state_version": shard_idx + 1}
    )
    t0 = time.perf_counter()
    ok, ops = plan_heuristic(snap, strategy="slack")
    plan_ms = (time.perf_counter() - t0) * 1000.0
    assert ok and len(ops) == 2000
    snap_p = snap.model_copy(update={"operations": tuple(ops)})
    p = ProposalBuilder(snap_p, f"agent-{shard_idx:03d}").build(
        idempotency_key=f"shard-{shard_idx:03d}",
        read_keys=["calendar:main"],
        actions=[Action(action_type=ActionType.UPDATE_PROMISE_DRAFT, ro_id="RO-0000", revised_promise_min=1140)],
    )
    rep = IndependentVerifier().verify(p, snap_p)
    assert rep.ok
    return plan_ms, rep.duration_ms, rep.ok


def main() -> None:
    v = IndependentVerifier()
    print(f"Environment: Python {platform.python_version()} | {platform.system()} {platform.machine()} | CPUs={os.cpu_count()}")
    print("=== Single-Rooftop Scaling Curve (O(N log N) heuristic vs verifier) ===")
    for n in (100, 500, 1000, 2000):
        snap = make_scale_snapshot(n)
        t0 = time.perf_counter()
        ok, ops = plan_heuristic(snap, strategy="slack")
        plan_ms = (time.perf_counter() - t0) * 1000.0
        assert ok and len(ops) == n
        snap_p = snap.model_copy(update={"operations": tuple(ops)})
        p = ProposalBuilder(snap_p, "agent-scale").build(
            idempotency_key=f"s-{n}",
            read_keys=["calendar:main"],
            actions=[Action(action_type=ActionType.UPDATE_PROMISE_DRAFT, ro_id="RO-0000", revised_promise_min=1140)],
        )
        rep = v.verify(p, snap_p)
        assert rep.ok
        print(f"  {n:4d} ops | plan={plan_ms:7.2f} ms | verify={rep.duration_ms:6.2f} ms | ok={rep.ok}")

    print("\n=== 200,000-Op End-to-End Benchmark (100 DISTINCT Tenant/Rooftop Shards x 2,000 Ops) ===")
    t_seq0 = time.perf_counter()
    seq_res = [_run_one_rooftop(i) for i in range(100)]
    seq_wall = time.perf_counter() - t_seq0
    p_seq = [r[0] for r in seq_res]
    v_seq = [r[1] for r in seq_res]
    print(
        f"  [SEQUENTIAL] 200,000 ops (100 distinct rooftops) | wall={seq_wall:.2f} s | "
        f"plan p50={statistics.median(p_seq):.2f} ms, p95={sorted(p_seq)[94]:.2f} ms | "
        f"verify p50={statistics.median(v_seq):.2f} ms, p95={sorted(v_seq)[94]:.2f} ms | violations=0"
    )

    t_conc0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=4) as pool:
        conc_res = list(pool.map(_run_one_rooftop, range(100)))
    conc_wall = time.perf_counter() - t_conc0
    assert all(r[2] for r in conc_res)
    print(
        f"  [MULTI-PROCESS 4-WORKER ProcessPoolExecutor] 200,000 ops (100 distinct rooftops) | wall={conc_wall:.2f} s | "
        f"throughput={200000.0 / conc_wall:,.0f} ops/s | violations=0"
    )


if __name__ == "__main__":
    main()
