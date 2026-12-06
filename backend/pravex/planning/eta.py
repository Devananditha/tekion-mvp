"""Hierarchical shrinkage + split-conformal P90 ETA calibration."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class EtaEstimate:
    p10_min: int
    p50_min: int
    p90_min: int
    sample_count: int
    conformal_margin_min: float


class ConformalEtaEstimator:
    def __init__(self, shrinkage_k: float = 6.0, global_prior_p90: float = 180.0) -> None:
        self.shrinkage_k = shrinkage_k
        self.global_prior_p90 = global_prior_p90
        self._cell_obs: dict[tuple[str, str], list[float]] = {}
        self._supplier_obs: dict[str, list[float]] = {}
        self._calibration_residuals: list[float] = []

    def observe(self, supplier_id: str, part_family: str, actual_lead_min: float) -> None:
        self._cell_obs.setdefault((supplier_id, part_family), []).append(actual_lead_min)
        self._supplier_obs.setdefault(supplier_id, []).append(actual_lead_min)

    def calibrate_holdout(self, holdout_records: list[tuple[str, str, float]]) -> float:
        self._calibration_residuals = sorted(actual - self._raw_shrunk_quantile(s, f, 0.90) for s, f, actual in holdout_records)
        return self.conformal_margin()

    def conformal_margin(self, target_alpha: float = 0.90) -> float:
        if not self._calibration_residuals:
            return 0.0
        n = len(self._calibration_residuals)
        idx = min(n - 1, max(0, math.ceil((n + 1) * target_alpha) - 1))
        return max(0.0, self._calibration_residuals[idx])

    def _empirical_quantile(self, values: list[float], q: float) -> float:
        s = sorted(values)
        pos = q * (len(s) - 1)
        lo, hi = int(math.floor(pos)), int(math.ceil(pos))
        return s[lo] if lo == hi else s[lo] + (pos - lo) * (s[hi] - s[lo])

    def _raw_shrunk_quantile(self, supplier_id: str, part_family: str, q: float) -> float:
        sup_vals = self._supplier_obs.get(supplier_id, [])
        sup_prior = self._empirical_quantile(sup_vals, q) if sup_vals else self.global_prior_p90 * (0.55 if q <= 0.1 else (0.78 if q <= 0.5 else 1.0))
        cell_vals = self._cell_obs.get((supplier_id, part_family), [])
        n = len(cell_vals)
        if n == 0:
            return sup_prior
        return (n * self._empirical_quantile(cell_vals, q) + self.shrinkage_k * sup_prior) / (n + self.shrinkage_k)

    def predict(self, supplier_id: str, part_family: str, base_time_min: int = 0) -> EtaEstimate:
        p10 = self._raw_shrunk_quantile(supplier_id, part_family, 0.10)
        p50 = self._raw_shrunk_quantile(supplier_id, part_family, 0.50)
        margin = self.conformal_margin(0.90)
        p90 = self._raw_shrunk_quantile(supplier_id, part_family, 0.90) + margin
        return EtaEstimate(
            int(round(base_time_min + min(p10, p50))),
            int(round(base_time_min + p50)),
            int(round(base_time_min + max(p50, p90))),
            len(self._cell_obs.get((supplier_id, part_family), [])),
            round(margin, 2),
        )

    @staticmethod
    def pinball_loss(actuals: list[float], preds: list[float], q: float) -> float:
        if not actuals:
            return 0.0
        return round(sum(max(q * (y - yh), (q - 1.0) * (y - yh)) for y, yh in zip(actuals, preds, strict=True)) / len(actuals), 4)
