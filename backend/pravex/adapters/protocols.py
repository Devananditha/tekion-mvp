from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from pravex.domain.events import DisruptionEvent
from pravex.domain.models import RooftopSnapshot


@dataclass(frozen=True)
class DeliveryReceipt:
    idempotency_key: str
    external_ref: str
    status: str


class DmsReadAdapter(Protocol):
    def fetch_snapshot(self, tenant_id: str, rooftop_id: str) -> RooftopSnapshot: ...
    def fetch_events(self, tenant_id: str, rooftop_id: str, since_cursor: str | None = None) -> list[DisruptionEvent]: ...


class DmsWriteAdapter(Protocol):
    def deliver(self, action_type: str, payload: dict[str, Any], idempotency_key: str) -> DeliveryReceipt: ...
    def lookup(self, idempotency_key: str) -> DeliveryReceipt | None: ...
