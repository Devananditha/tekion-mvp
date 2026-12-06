"""Durable outbox worker with FOR UPDATE SKIP LOCKED (Postgres) and UNCERTAIN reconciliation."""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime, timedelta
from typing import Any

from pravex.adapters.protocols import DmsWriteAdapter
from pravex.domain.errors import DeliveryRejectedError, DeliveryTimeoutError
from pravex.domain.proposals import OutboxStatus
from pravex.state.db import Database


def compute_backoff_seconds(attempts: int, base_s: float = 2.0, cap_s: float = 60.0) -> float:
    exp = min(cap_s, base_s * (2 ** max(0, attempts - 1)))
    return float(round(exp + random.uniform(0.0, exp * 0.25), 2))


class OutboxWorker:
    def __init__(self, db: Database, adapter: DmsWriteAdapter, max_attempts: int = 5) -> None:
        self.db = db
        self.adapter = adapter
        self.max_attempts = max_attempts

    def run_once(self, tenant_id: str, rooftop_id: str, now: datetime | None = None) -> dict[str, int]:
        current = now or datetime.now(UTC)
        counts = {"sent": 0, "uncertain": 0, "failed": 0, "dead_letter": 0}
        claimed: list[dict[str, Any]] = []
        with self.db.begin_scoped(tenant_id, rooftop_id, write=True) as tx:
            lock_clause = " FOR UPDATE SKIP LOCKED" if tx.dialect == "postgres" else ""  # fixed literal, not input
            rows = tx.fetchall(  # noqa: S608
                f"SELECT outbox_id, action_type, payload, idempotency_key, attempts FROM outbox "
                f"WHERE tenant_id = %s AND rooftop_id = %s AND status IN ('PENDING', 'FAILED') "
                f"AND (next_attempt_at IS NULL OR next_attempt_at <= %s) ORDER BY outbox_id LIMIT 20{lock_clause}",
                (tenant_id, rooftop_id, current.isoformat()),
            )
            for row in rows:
                row["attempts"] = int(row["attempts"]) + 1
                tx.execute("UPDATE outbox SET status = %s, attempts = %s WHERE outbox_id = %s", (OutboxStatus.SENDING.value, row["attempts"], row["outbox_id"]))
                claimed.append(row)

        for row in claimed:
            payload = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
            try:
                self.adapter.deliver(row["action_type"], payload, idempotency_key=row["idempotency_key"])
                self._mark(tenant_id, rooftop_id, row["outbox_id"], OutboxStatus.CONFIRMED, None, None)
                counts["sent"] += 1
            except DeliveryTimeoutError as exc:
                self._mark(tenant_id, rooftop_id, row["outbox_id"], OutboxStatus.UNCERTAIN, None, exc.message)
                counts["uncertain"] += 1
            except DeliveryRejectedError as exc:
                if int(row["attempts"]) >= self.max_attempts:
                    self._mark(tenant_id, rooftop_id, row["outbox_id"], OutboxStatus.DEAD_LETTER, None, exc.message)
                    counts["dead_letter"] += 1
                else:
                    retry_at = (current + timedelta(seconds=compute_backoff_seconds(int(row["attempts"])))).isoformat()
                    self._mark(tenant_id, rooftop_id, row["outbox_id"], OutboxStatus.FAILED, retry_at, exc.message)
                    counts["failed"] += 1
        return counts

    def reconcile_uncertain(self, tenant_id: str, rooftop_id: str) -> dict[str, int]:
        stats = {"confirmed": 0, "requeued": 0}
        with self.db.begin_scoped(tenant_id, rooftop_id, write=False) as tx:
            rows = tx.fetchall(
                "SELECT outbox_id, idempotency_key FROM outbox WHERE tenant_id = %s AND rooftop_id = %s AND status = 'UNCERTAIN'", (tenant_id, rooftop_id)
            )
        for row in rows:
            if self.adapter.lookup(row["idempotency_key"]) is not None:
                self._mark(tenant_id, rooftop_id, row["outbox_id"], OutboxStatus.CONFIRMED, None, None)
                stats["confirmed"] += 1
            else:
                self._mark(tenant_id, rooftop_id, row["outbox_id"], OutboxStatus.PENDING, None, None)
                stats["requeued"] += 1
        return stats

    def _mark(self, tenant_id: str, rooftop_id: str, outbox_id: str, status: OutboxStatus, next_attempt_at: str | None, last_error: str | None) -> None:
        with self.db.begin_scoped(tenant_id, rooftop_id, write=True) as tx:
            tx.execute(
                "UPDATE outbox SET status = %s, next_attempt_at = %s, last_error = %s WHERE tenant_id = %s AND rooftop_id = %s AND outbox_id = %s",
                (status.value, next_attempt_at, last_error, tenant_id, rooftop_id, outbox_id),
            )


def list_rooftops_with_pending_outbox(db: Database) -> list[tuple[str, str]]:
    """Scan scopes that have undelivered intents. On Postgres this goes through a SECURITY DEFINER
    function, so the restricted app role never needs a cross-tenant SELECT on outbox."""
    if db.dialect == "postgres":
        with db._get_pool().connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT tenant_id, rooftop_id FROM pravex_rooftops_with_pending_outbox()")
            rows = cur.fetchall()
            conn.commit()
        return [(str(r[0]), str(r[1])) for r in rows]
    import sqlite3

    conn = sqlite3.connect(db._sqlite_path)
    try:
        rows = conn.execute("SELECT DISTINCT tenant_id, rooftop_id FROM outbox WHERE status IN ('PENDING','FAILED','UNCERTAIN')").fetchall()
    finally:
        conn.close()
    return [(str(r[0]), str(r[1])) for r in rows]


def run_forever(db: Database, adapter: DmsWriteAdapter, *, poll_s: float = 2.0, max_cycles: int | None = None) -> int:
    """Poll loop with graceful SIGTERM/SIGINT shutdown. Returns the number of cycles run."""
    import signal
    import time

    stop = {"flag": False}

    def _handle(_sig: int, _frame: object) -> None:
        stop["flag"] = True

    try:
        signal.signal(signal.SIGTERM, _handle)
        signal.signal(signal.SIGINT, _handle)
    except ValueError:  # not in main thread (tests)
        pass

    worker = OutboxWorker(db, adapter)
    cycles = 0
    while not stop["flag"] and (max_cycles is None or cycles < max_cycles):
        for tenant_id, rooftop_id in list_rooftops_with_pending_outbox(db):
            worker.run_once(tenant_id, rooftop_id)
            worker.reconcile_uncertain(tenant_id, rooftop_id)
        cycles += 1
        if max_cycles is None or cycles < max_cycles:
            time.sleep(poll_s)
    return cycles


def main() -> None:
    from pravex.adapters.simulated_dms import ShadowDmsAdapter
    from pravex.config import get_settings
    from pravex.logging import configure_logging

    cfg = get_settings()
    cfg.assert_safe_for_environment()
    log = configure_logging()
    if cfg.enable_dms_writeback:
        raise SystemExit("PRAVEX_ENABLE_DMS_WRITEBACK=true requires a partner-approved DmsWriteAdapter (stage P4); none is configured in this build.")
    db = Database(cfg.database_url)
    log.info("outbox_worker_started mode=shadow poll_s=%s", cfg.outbox_poll_s)
    cycles = run_forever(db, ShadowDmsAdapter(), poll_s=cfg.outbox_poll_s)
    log.info("outbox_worker_stopped cycles=%s", cycles)
    db.close()


if __name__ == "__main__":
    main()
