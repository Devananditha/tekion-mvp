"""Validated disruption and source events."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import Field

from pravex.domain.models import StrictModel


class DisruptionType(str, Enum):
    PARTS_DELAY = "PARTS_DELAY"
    TECH_ABSENCE = "TECH_ABSENCE"
    BAY_OUTAGE = "BAY_OUTAGE"
    QUOTE_UPDATE = "QUOTE_UPDATE"


class DisruptionEvent(StrictModel):
    event_id: str = Field(min_length=1, max_length=64)
    tenant_id: str = Field(min_length=1, max_length=64)
    rooftop_id: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=128)
    disruption_type: DisruptionType
    target_id: str = Field(min_length=1, max_length=64)
    delay_min: int = Field(default=0, ge=0, le=10_000)
    revised_eta_min: int | None = Field(default=None, ge=0, le=100_000)
    source: str = Field(default="synthetic_adapter", max_length=64)
    observed_at: datetime
