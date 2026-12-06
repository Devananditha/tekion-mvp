"""Strict Pydantic API request schemas rejecting booleans, NaN/inf, negative amounts, and unknown fields."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _reject_bool_and_non_finite(value: Any, *, allow_zero: bool = True) -> float:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not permitted for numeric financial fields.")
    if not isinstance(value, (int, float)):
        raise ValueError(f"Expected finite numeric value, got {type(value).__name__}.")
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError("NaN and infinity values are not permitted.")
    if allow_zero and fval < 0.0:
        raise ValueError("Financial amounts must be non-negative.")
    if not allow_zero and fval <= 0.0:
        raise ValueError("FX rate must be strictly positive.")
    return fval


class RecordPnLRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Literal["USD", "INR"] = "USD"
    fx_rate_from_usd: float | None = None
    contribution_per_bay_hour_usd: float = 120.0
    expedite_freight_usd: float = 0.0
    handling_friction_usd: float = 0.0
    part_eta_override: dict[str, int] = Field(default_factory=dict)

    @field_validator("contribution_per_bay_hour_usd", "expedite_freight_usd", "handling_friction_usd", mode="before")
    @classmethod
    def _validate_non_negative_amount(cls, v: Any) -> float:
        return _reject_bool_and_non_finite(v, allow_zero=True)

    @field_validator("fx_rate_from_usd", mode="before")
    @classmethod
    def _validate_fx_rate(cls, v: Any) -> float | None:
        if v is None:
            return None
        return _reject_bool_and_non_finite(v, allow_zero=False)


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_s: float | None = Field(default=None, gt=0.05, le=30.0)
    source_event_ids: list[str] = Field(default_factory=list, max_length=32)


class ApproveRequest(BaseModel):
    """Only a reason: the approver identity always comes from the verified JWT."""

    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=2000)


class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4000)


class IntakeConfirmRequest(BaseModel):
    """The manager confirms the draft the intake produced; the server re-extracts and compares."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4000)
    part_id: str = Field(min_length=1, max_length=64)
    revised_eta_min: int = Field(ge=0, le=100_000)


class ImportRequest(BaseModel):
    """A dealer export sent for import. `check` reads it and reports; `load` also writes the accepted orders."""

    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(min_length=1, max_length=2_800_000)  # about 2 MB once decoded
    mode: Literal["check", "load"] = "check"


class LoadScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seed: int = Field(default=1000, ge=0, le=10_000_000)
    archetype: str = Field(default="metro", pattern="^(small|metro|high_volume)$")


class WhatIfRequest(BaseModel):
    """Sandbox perturbation of the current snapshot. Never persisted, never proposed."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE", "PART_ARRIVES"]
    target_id: str = Field(min_length=1, max_length=64)
    delay_min: int = Field(default=0, ge=0, le=720)
    budget_s: float = Field(default=1.2, gt=0.2, le=5.0)


class QuoteJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_min: int = Field(ge=5, le=600)
    required_skill: str = Field(default="general", pattern="^[a-z_]{1,32}$")
    required_bay_capability: str = Field(default="general", pattern="^[a-z_]{1,32}$")
    required_cert: str | None = Field(default=None, pattern="^[a-z_]{1,32}$")
    vehicle_weight_kg: int = Field(default=1800, ge=300, le=10_000)


class PromiseQuoteRequest(BaseModel):
    """Jobs of a vehicle being written up, in the order they will be done. Read-only: nothing is saved."""

    model_config = ConfigDict(extra="forbid")
    jobs: list[QuoteJob] = Field(min_length=1, max_length=6)


class NetworkMembershipRequest(BaseModel):
    """Promise Network: this rooftop joins a dealer group (admin)."""

    model_config = ConfigDict(extra="forbid")
    group_id: str = Field(pattern="^[a-zA-Z0-9_-]{1,48}$")
    display_name: str = Field(min_length=1, max_length=60, pattern=r"^[\w .,&'-]{1,60}$")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    shares_capacity: bool = True


class QuoteCalibrationRequest(BaseModel):
    """A rooftop's fitted Promise Quote calibration (confidence told -> model quantile)."""

    model_config = ConfigDict(extra="forbid")
    mapping: dict[str, float]
    history_quotes: int = Field(ge=200, le=10_000_000, description="quotes with a known outcome the fit used; at least 200")

    @field_validator("mapping")
    @classmethod
    def _check(cls, v: dict[str, float]) -> dict[str, float]:
        if not v or set(v) - {"0.8", "0.9", "0.95"}:
            raise ValueError("keys must be among 0.8, 0.9, 0.95")
        if any(not 0.5 <= x <= 0.995 for x in v.values()):
            raise ValueError("model quantiles must be between 0.5 and 0.995")
        return v


class RecoveryJobRequest(BaseModel):
    """An asynchronous recovery or protect run for the planner workers."""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["recover", "protect"] = "recover"
    budget_s: float | None = Field(default=None, ge=0.2, le=30.0)


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ro_id: str | None = Field(default=None, max_length=64)


class HubFixtureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seed: int | None = Field(default=None, ge=0, le=100_000)


class CabinReportRequest(BaseModel):
    """A vehicle owner's own words. Classified into a system/region only; never names a part."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=3, max_length=500)


class CabinBookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=3, max_length=500)
    slot_start_min: int = Field(ge=0, le=2880)


class CabinSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ro_id: str = Field(default="RO-207", min_length=1, max_length=64)


class CompleteRoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ro_id: str = Field(min_length=1, max_length=64)
