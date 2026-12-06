"""Planner worker: runs recovery and protect jobs outside the web process.

Every worker claims the oldest queued job across all tenants (PostgreSQL: FOR UPDATE SKIP LOCKED inside a
SECURITY DEFINER function), plans it with the same code as the synchronous route, stores the proposal through
the Promise Kernel and writes the answer to the job row. Capacity = number of worker processes, shared by
every API replica; a job whose worker dies is re-claimed after ``stale_s`` (at most 3 attempts).

  PRAVEX_DATABASE_URL=... python -m pravex.worker.planner            # one worker; run one per spare core
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import time
import traceback

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from pravex.config import get_settings
from pravex.domain.errors import PravexError
from pravex.domain.models import AutonomyLevel, Principal
from pravex.kernel.commit import PromiseKernel
from pravex.planning.economics import EconomicWeights
from pravex.policy.rules import PolicyEngine
from pravex.services.recovery import NothingToProtect, recovery_payload, run_recovery
from pravex.state.db import Database
from pravex.state.read import ReadRepository


class PlannerWorker:
    def __init__(self, db: Database, *, worker_id: str | None = None, stale_s: float = 90.0) -> None:
        cfg = get_settings()
        self.db = db
        self.read = ReadRepository(db)
        self.kernel = PromiseKernel(db=db, read_repo=self.read, policy=PolicyEngine(autonomy_level=AutonomyLevel(cfg.autonomy_level)))
        self.weights = EconomicWeights()
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
        self.stale_s = stale_s

    def run_once(self) -> str | None:
        """Claim and run one job. Returns its id, or None when the queue is empty."""
        claimed = self.kernel.claim_planner_job(self.worker_id, self.stale_s)
        if claimed is None:
            return None
        job_id, tenant, rooftop = claimed
        job = self.read.get_planner_job(tenant, rooftop, job_id)
        if job is None:  # cannot happen inside one database; be safe
            return job_id
        try:
            actor = Principal.model_validate(job["requested_by"])
            snap = self.read.get_snapshot(tenant, rooftop)
            out = run_recovery(self.kernel, snap, actor, weights=self.weights, budget_s=job["budget_s"], mode=job["kind"])
            self.kernel.finish_planner_job(tenant, rooftop, job_id, "DONE", recovery_payload(out))
        except NothingToProtect as exc:
            self.kernel.finish_planner_job(tenant, rooftop, job_id, "DONE", {"run_id": None, "proposal": None, "nothing_to_protect": str(exc)})
        except (PravexError, ValidationError, SQLAlchemyError, ValueError, KeyError, RuntimeError, TimeoutError) as exc:
            # an expected failure is recorded and the worker keeps serving. Anything else crashes the worker on
            # purpose: the job stays RUNNING, is re-claimed after ``stale_s`` and closed as FAILED after 3 attempts.
            self.kernel.finish_planner_job(
                tenant, rooftop, job_id, "FAILED", None, f"{type(exc).__name__}: {exc}"[:500] + "\n" + traceback.format_exc(limit=3)[-800:]
            )
        return job_id


def run_forever(db: Database, *, poll_s: float = 0.25, max_jobs: int | None = None) -> int:
    stop = {"flag": False}

    def _stop(*_: object) -> None:
        stop["flag"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    w = PlannerWorker(db)
    done = 0
    while not stop["flag"] and (max_jobs is None or done < max_jobs):
        if w.run_once() is None:
            time.sleep(poll_s)
        else:
            done += 1
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description="PRAVEX planner worker")
    ap.add_argument("--poll-s", type=float, default=0.25)
    ap.add_argument("--max-jobs", type=int, default=None)
    a = ap.parse_args()
    cfg = get_settings()
    run_forever(Database(cfg.database_url, pool_min=1, pool_max=2), poll_s=a.poll_s, max_jobs=a.max_jobs)


if __name__ == "__main__":
    main()
