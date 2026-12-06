"""Append-only SHA-256 hash-chained audit log and tamper verifier."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from pravex.state.db import ScopedTransaction

GENESIS_HASH = "GENESIS"


def compute_row_hash(prev_hash: str, payload: dict[str, Any], at_iso: str) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash}|{canonical}|{at_iso}".encode()).hexdigest()


class HashChainedAudit:
    def append(self, tx: ScopedTransaction, kind: str, payload: dict[str, Any], at: datetime | None = None) -> str:
        last = tx.fetchone("SELECT row_hash FROM audit_log WHERE tenant_id = %s AND rooftop_id = %s ORDER BY seq DESC LIMIT 1", (tx.tenant_id, tx.rooftop_id))
        prev_hash = last["row_hash"] if last else GENESIS_HASH
        at_iso = (at or datetime.now(UTC)).isoformat()
        row_hash = compute_row_hash(prev_hash, payload, at_iso)
        tx.execute(
            "INSERT INTO audit_log (tenant_id, rooftop_id, kind, payload, prev_hash, row_hash, at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (tx.tenant_id, tx.rooftop_id, kind, json.dumps(payload, sort_keys=True, separators=(",", ":")), prev_hash, row_hash, at_iso),
        )
        return row_hash


def verify_audit_chain(rows: list[dict[str, Any]]) -> tuple[bool, int | None]:
    expected_prev = GENESIS_HASH
    for row in rows:
        seq = int(row["seq"])
        if row["prev_hash"] != expected_prev:
            return False, seq
        payload = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
        if compute_row_hash(expected_prev, payload, row["at"]) != row["row_hash"]:
            return False, seq
        expected_prev = row["row_hash"]
    return True, None
