"""PromiseKernel: the single public mutating entry point for operational state."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from pravex.domain.errors import PolicyDeniedError, ProposalContractError, ScopeMismatchError
from pravex.domain.events import DisruptionEvent
from pravex.domain.models import Operation, Principal, RepairOrder, RooftopSnapshot
from pravex.domain.proposals import (
    ApprovalInput,
    CommitResult,
    CommitStatus,
    Proposal,
    ProposalStatus,
    VerificationReport,
)
from pravex.kernel.audit import HashChainedAudit
from pravex.kernel.fsm import transition
from pravex.policy.rules import PolicyEngine
from pravex.state.db import Database
from pravex.state.read import ReadRepository
from pravex.state.write import KernelWriteRepository
from pravex.verify.constraints import IndependentVerifier

MAX_PROPOSAL_TTL = timedelta(minutes=60)


class PromiseKernel:
    def __init__(self, db: Database, read_repo: ReadRepository, verifier: IndependentVerifier | None = None, policy: PolicyEngine | None = None) -> None:
        self.db = db
        self.read_repo = read_repo
        self._write_repo = KernelWriteRepository()
        self.verifier = verifier or IndependentVerifier()
        self.policy = policy or PolicyEngine()
        self.audit = HashChainedAudit()

    def seed_rooftop(self, snapshot: RooftopSnapshot) -> None:
        with self.db.begin_scoped(snapshot.tenant_id, snapshot.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            prev = tx.fetchone("SELECT state_version FROM rooftop_meta WHERE tenant_id = %s AND rooftop_id = %s", (snapshot.tenant_id, snapshot.rooftop_id))
            if prev is not None and int(prev["state_version"]) >= snapshot.state_version:
                # state_version must never repeat: caches and OCC are keyed on it
                snapshot = snapshot.model_copy(update={"state_version": int(prev["state_version"]) + 1})
            self._write_repo.seed_snapshot(tx, snapshot)
            self.audit.append(tx, "SEED", {"state_version": snapshot.state_version, "snapshot_hash": snapshot.snapshot_hash()})

    def set_group_membership(
        self, tenant_id: str, rooftop_id: str, *, group_id: str, display_name: str, lat: float, lon: float, shares_capacity: bool = True
    ) -> None:
        """Promise Network: a rooftop joins a dealer group or changes whether it shares capacity (audited)."""
        with self.db.begin_scoped(tenant_id, rooftop_id, write=True) as tx:
            self._write_repo.upsert_group_membership(tx, group_id, display_name, lat, lon, shares_capacity)
            self.audit.append(tx, "GROUP_MEMBERSHIP", {"group_id": group_id, "display_name": display_name, "shares_capacity": shares_capacity})

    def set_quote_calibration(self, tenant_id: str, rooftop_id: str, mapping: dict[float, float], history_quotes: int) -> None:
        """Store the rooftop's fitted Promise Quote calibration (audited)."""
        from datetime import UTC, datetime

        with self.db.begin_scoped(tenant_id, rooftop_id, write=True) as tx:
            self._write_repo.upsert_quote_calibration(tx, mapping, history_quotes, datetime.now(UTC).isoformat())
            self.audit.append(tx, "QUOTE_CALIBRATION", {"mapping": {str(k): v for k, v in mapping.items()}, "history_quotes": history_quotes})

    # ----- planner job queue -----
    def enqueue_planner_job(self, actor: Principal, kind: str, budget_s: float | None) -> str:
        import time
        import uuid

        job_id = f"PJ-{uuid.uuid4().hex[:16]}"
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            self._write_repo.insert_planner_job(tx, job_id, kind, budget_s, actor.model_dump(mode="json"), time.time())
        return job_id

    def claim_planner_job(self, worker_id: str, stale_s: float = 90.0) -> tuple[str, str, str] | None:
        """Oldest queued job (or one whose worker died), across every tenant. Postgres: a SECURITY DEFINER
        function with FOR UPDATE SKIP LOCKED, so any number of workers on any number of hosts never take the
        same job. SQLite (local): one writer at a time, serialised by BEGIN IMMEDIATE."""
        import time

        if self.db.dialect == "postgres":
            with self.db._get_pool().connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT job_id, tenant_id, rooftop_id FROM pravex_claim_planner_job(%s, %s)", (worker_id, stale_s))
                row = cur.fetchone()
                conn.commit()
            return (str(row[0]), str(row[1]), str(row[2])) if row else None
        import sqlite3

        conn = sqlite3.connect(self.db._sqlite_path, timeout=30.0, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = time.time()
            r = conn.execute(
                "SELECT job_id, tenant_id, rooftop_id FROM planner_job "
                "WHERE status = 'QUEUED' OR (status = 'RUNNING' AND started_s < ? AND attempts < 3) ORDER BY created_s LIMIT 1",
                (now - stale_s,),
            ).fetchone()
            if r is not None:
                conn.execute(
                    "UPDATE planner_job SET status = 'RUNNING', worker_id = ?, started_s = ?, attempts = attempts + 1 WHERE job_id = ?", (worker_id, now, r[0])
                )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return (str(r[0]), str(r[1]), str(r[2])) if r else None

    def finish_planner_job(
        self, tenant_id: str, rooftop_id: str, job_id: str, status: str, result: dict[str, Any] | None = None, error: str | None = None
    ) -> None:
        import time

        with self.db.begin_scoped(tenant_id, rooftop_id, write=True) as tx:
            self._write_repo.finish_planner_job(tx, job_id, status, result, error, time.time())

    def ingest_event(self, event: DisruptionEvent, actor: Principal) -> bool:
        if event.tenant_id != actor.tenant_id or event.rooftop_id != actor.rooftop_id:
            raise ScopeMismatchError("Event tenant/rooftop does not match verified JWT scope.")
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            created = self._write_repo.append_disruption_event(tx, event)
            if created:
                self.audit.append(tx, "EVENT_INGESTED", event.model_dump(mode="json"))
            return created

    def submit_proposal(self, proposal: Proposal, actor: Principal) -> tuple[Proposal, VerificationReport]:
        if proposal.tenant_id != actor.tenant_id or proposal.rooftop_id != actor.rooftop_id:
            raise ScopeMismatchError("Proposal scope does not match caller tenant/rooftop.")
        self.policy.check_can_propose(actor)
        if actor.role.value == "agent" and proposal.proposer_id != actor.sub:
            raise ScopeMismatchError("Agents may only submit proposals under their own identity.")
        errors = proposal.contract_errors()
        if proposal.expires_at - datetime.now(UTC) > MAX_PROPOSAL_TTL:
            errors.append(f"expires_at exceeds the {int(MAX_PROPOSAL_TTL.total_seconds() // 60)}-minute maximum")
        if errors:
            raise ProposalContractError("Proposal violates the kernel contract.", {"errors": errors})
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            snapshot = self.read_repo.load_snapshot_in_tx(tx)
            report = self.verifier.verify(proposal, snapshot)
            updated = transition(proposal, ProposalStatus.VERIFIED if report.ok else ProposalStatus.REJECTED)
            stored = self._write_repo.save_new_proposal(tx, updated, report)
            self.audit.append(
                tx,
                "PROPOSAL_VERIFIED" if report.ok else "PROPOSAL_REJECTED",
                {"proposal_id": str(stored.proposal_id), "ok": report.ok, "violations": len(report.violations)},
            )
            return stored, report

    def commit(self, proposal_id: UUID, approval: ApprovalInput | None, actor: Principal, *, now: datetime | None = None) -> CommitResult:
        current_time = now or datetime.now(UTC)
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            proposal, stored_result = self._write_repo.load_proposal(tx, proposal_id)

            if proposal.status == ProposalStatus.COMMITTED and stored_result is not None:
                return stored_result.model_copy(update={"status": CommitStatus.ALREADY_COMMITTED, "http_status": 200})

            if proposal.tenant_id != actor.tenant_id or proposal.rooftop_id != actor.rooftop_id:
                raise ScopeMismatchError("Cross-tenant or cross-rooftop commit rejected.")

            if current_time > proposal.expires_at:
                res = CommitResult(status=CommitStatus.EXPIRED, http_status=410, proposal_id=proposal.proposal_id, message="Proposal expired before commit.")
                if proposal.status in (ProposalStatus.DRAFT, ProposalStatus.VERIFIED, ProposalStatus.APPROVED):
                    proposal = transition(proposal, ProposalStatus.EXPIRED)
                self._write_repo.update_proposal_outcome(tx, proposal.proposal_id, proposal.status, None, res)
                self.audit.append(tx, "EXPIRED", {"proposal_id": str(proposal.proposal_id)})
                return res

            try:
                self.policy.authorise(proposal, approval, actor)
            except PolicyDeniedError as exc:
                res = CommitResult(status=CommitStatus.POLICY_DENIED, http_status=403, proposal_id=proposal.proposal_id, message=exc.message)
                self.audit.append(tx, "POLICY_DENY", {"proposal_id": str(proposal.proposal_id), "actor_id": actor.sub, "reason": exc.message})
                return res

            stale_entities = self._write_repo.batch_version_diff(tx, proposal.read_set)
            if stale_entities:
                res = CommitResult(
                    status=CommitStatus.STALE_READ_SET,
                    http_status=409,
                    proposal_id=proposal.proposal_id,
                    stale_entities=tuple(stale_entities),
                    message="Read-set entities drifted; zero writes applied.",
                )
                if proposal.status in (ProposalStatus.VERIFIED, ProposalStatus.APPROVED):
                    proposal = transition(proposal, ProposalStatus.STALE)
                self._write_repo.update_proposal_outcome(tx, proposal.proposal_id, proposal.status, None, res)
                self.audit.append(tx, "STALE", {"proposal_id": str(proposal.proposal_id), "stale_entities": stale_entities})
                return res

            live_snapshot = self.read_repo.load_snapshot_in_tx(tx)
            report = self.verifier.verify(proposal, live_snapshot)
            if not report.ok:
                res = CommitResult(
                    status=CommitStatus.VERIFIER_REJECTED,
                    http_status=422,
                    proposal_id=proposal.proposal_id,
                    violations=report.violations,
                    message="Independent C1-C7 verifier rejected proposal; zero writes applied.",
                )
                if proposal.status in (ProposalStatus.DRAFT, ProposalStatus.VERIFIED):
                    proposal = transition(proposal, ProposalStatus.REJECTED)
                self._write_repo.update_proposal_outcome(tx, proposal.proposal_id, proposal.status, report, res)
                self.audit.append(
                    tx, "REJECT", {"proposal_id": str(proposal.proposal_id), "violations": [v.model_dump(mode="json") for v in report.violations]}
                )
                return res

            if proposal.status == ProposalStatus.VERIFIED:
                proposal = transition(proposal, ProposalStatus.APPROVED)
            if approval is not None:
                self._write_repo.record_approval(tx, proposal.proposal_id, approval)

            new_state_version, changes = self._write_repo.apply_actions(tx, proposal.proposal_id, proposal.actions)
            outbox_ids = self._write_repo.enqueue_outbox(tx, proposal)
            proposal = transition(proposal, ProposalStatus.COMMITTED)

            res = CommitResult(
                status=CommitStatus.COMMITTED,
                http_status=200,
                proposal_id=proposal.proposal_id,
                new_state_version=new_state_version,
                outbox_ids=outbox_ids,
                message="Proposal committed atomically.",
            )
            self._write_repo.update_proposal_outcome(tx, proposal.proposal_id, proposal.status, report, res)
            self.audit.append(
                tx,
                "COMMIT",
                {
                    "proposal_id": str(proposal.proposal_id),
                    "proposal_hash": proposal.proposal_hash(),
                    "approver": approval.actor_id if approval else "A3_POLICY",
                    "new_state_version": new_state_version,
                    "outbox_count": len(outbox_ids),
                    "changes": changes,
                },
            )
            return res

    def record_pnl_statement(self, actor: Principal, currency: str, statement_payload: dict[str, object]) -> str:
        """Persist an auditable P&L statement inside the kernel serial lock with a hash-chained audit entry."""
        if statement_payload.get("tenant_id") != actor.tenant_id or statement_payload.get("rooftop_id") != actor.rooftop_id:
            raise ScopeMismatchError("P&L statement scope does not match caller tenant/rooftop.")
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            pnl_id = self._write_repo.save_pnl_statement(tx, currency, dict(statement_payload))
            self.audit.append(
                tx, "PNL_RECORDED", {"pnl_id": pnl_id, "currency": currency, "net_profit_vs_unmitigated": statement_payload.get("net_profit_vs_unmitigated")}
            )
            return pnl_id

    def record_recovery_run(
        self,
        actor: Principal,
        run_id: str,
        proposal_id: str | None,
        state_version: int,
        planner: str,
        payload: dict[str, object],
        basis_sha256: str | None = None,
    ) -> None:
        """Persist the planner's evidence (baselines, costs, bound) next to its proposal, audited.

        ``basis_sha256`` fixes the run's billing basis in the hash chain in the same transaction, so
        the value later billed from the Verified Promise Ledger cannot be edited after the fact.
        """
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            self._write_repo.save_recovery_run(tx, run_id, proposal_id, state_version, planner, dict(payload))
            audit: dict[str, object] = {"run_id": run_id, "proposal_id": proposal_id, "requested_by": actor.sub, "planner": planner}
            if basis_sha256:
                audit["basis_sha256"] = basis_sha256
            self.audit.append(tx, "RECOVERY_RUN", audit)

    def apply_supplier_eta(self, actor: Principal, event: DisruptionEvent, part_id: str, eta_p50_min: int, eta_p90_min: int) -> int:
        """Record a human-confirmed supplier ETA (drafted by AI intake) and mirror it into the state.

        Like a DMS sync, this is a source update, not a PRAVEX decision: the event, the new ETA and an
        audit row are written together under the rooftop lock, and the state version moves so every
        open proposal built on the old ETA goes stale.
        """
        if event.tenant_id != actor.tenant_id or event.rooftop_id != actor.rooftop_id:
            raise ScopeMismatchError("Event tenant/rooftop does not match verified JWT scope.")
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            self._write_repo.append_disruption_event(tx, event)
            version = self._write_repo.apply_part_eta(tx, part_id, eta_p50_min, eta_p90_min)
            self.audit.append(
                tx,
                "SUPPLIER_ETA_CONFIRMED",
                {"event_id": event.event_id, "part_id": part_id, "eta_p50_min": eta_p50_min, "eta_p90_min": eta_p90_min, "confirmed_by": actor.sub},
            )
            return version

    def apply_source_update(self, actor: Principal, op_id: str, fields: dict[str, object], *, source: str) -> int:
        """Record a host-DMS change (e.g. a technician finding) under the rooftop lock, audited.

        This is the read-only overlay's sync path: the DMS is authoritative and PRAVEX mirrors it.
        It is not a PRAVEX decision and never goes through the proposal path.
        """
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            version = self._write_repo.apply_source_update(tx, op_id, dict(fields))
            self.audit.append(tx, "SOURCE_SYNC", {"op_id": op_id, "fields": sorted(fields), "source": source, "recorded_by": actor.sub})
            return version

    def apply_appointment(self, actor: Principal, ro: RepairOrder, ops: list[Operation], *, source: str) -> int:
        """Record a DMS-created appointment (e.g. booked by the vehicle owner from the Cabin). Audited, never a PRAVEX decision."""
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            version = self._write_repo.insert_appointment(tx, ro, ops)
            self.audit.append(tx, "APPOINTMENT_BOOKED", {"ro_id": ro.ro_id, "op_ids": [o.op_id for o in ops], "source": source, "requested_by": actor.sub})
            return version

    def import_repair_orders(self, actor: Principal, ros: list[RepairOrder], ops: list[Operation], *, source: str, summary: dict[str, object]) -> int:
        """Load repair orders read from a dealer's DMS export. Like any DMS sync this records what the
        dealer already has; it is audited as RO_IMPORT and never goes through the proposal path."""
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            version = self._write_repo.insert_repair_orders(tx, ros, ops)
            self.audit.append(
                tx,
                "RO_IMPORT",
                {"ro_ids": [r.ro_id for r in ros], "jobs": len(ops), "source": source, "summary": summary, "loaded_by": actor.sub},
            )
            return version

    def apply_job_completion(self, actor: Principal, closes: list[tuple[str, int, int]], *, source: str) -> int:
        """Record jobs closed in the DMS by the technician. Audited as SOURCE_SYNC."""
        with self.db.begin_scoped(actor.tenant_id, actor.rooftop_id, write=True) as tx:
            tx.acquire_rooftop_serial_lock()
            version = self._write_repo.complete_operations(tx, closes)
            self.audit.append(
                tx,
                "SOURCE_SYNC",
                {"op_id": ",".join(c[0] for c in closes), "fields": ["state", "start_min", "end_min"], "source": source, "recorded_by": actor.sub},
            )
            return version
