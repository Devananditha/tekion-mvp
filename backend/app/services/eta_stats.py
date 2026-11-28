from __future__ import annotations

from dataclasses import dataclass, field
import math


@dataclass
class WelfordStats:
    """Online mean and variance estimator (Welford, 1962)."""

    count: int = 0
    mean: float = 0.0
    m2: float = 0.0

    def update(self, value: float) -> None:
        """Incorporate one new observation in O(1) time and space."""
        x = float(value)
        self.count += 1
        delta = x - self.mean
        self.mean += delta / self.count
        delta2 = x - self.mean
        self.m2 += delta * delta2

    @property
    def variance(self) -> float:
        """Return sample variance (ddof=1), or 0.0 when fewer than 2 samples exist."""
        if self.count < 2:
            return 0.0
        return self.m2 / (self.count - 1)

    @property
    def std_dev(self) -> float:
        """Return sample standard deviation."""
        return math.sqrt(max(0.0, self.variance))


class P2QuantileEstimator:
    """Streaming quantile estimator using the Jain & Chlamtac (1985) P^2 algorithm."""

    def __init__(self, p: float) -> None:
        if not 0.0 < p < 1.0:
            raise ValueError(f"Quantile p must lie in (0, 1); got {p}")
        self.p = float(p)
        self.count = 0
        self._initial: list[float] = []
        self._q: list[float] = [0.0] * 5
        self._n: list[int] = [0, 1, 2, 3, 4]
        self._np: list[float] = [0.0, 2.0 * self.p, 4.0 * self.p, 2.0 + 2.0 * self.p, 4.0]
        self._dn: list[float] = [0.0, self.p / 2.0, self.p, (1.0 + self.p) / 2.0, 1.0]

    def update(self, value: float) -> None:
        """Update the 5 markers with one streaming observation."""
        x = float(value)
        self.count += 1
        if self.count <= 5:
            self._initial.append(x)
            if self.count == 5:
                self._initial.sort()
                self._q = list(self._initial)
                self._initial.clear()
            return

        if x < self._q[0]:
            self._q[0] = x
            k = 0
        elif x < self._q[1]:
            k = 0
        elif x < self._q[2]:
            k = 1
        elif x < self._q[3]:
            k = 2
        elif x <= self._q[4]:
            k = 3
        else:
            self._q[4] = x
            k = 3

        for i in range(k + 1, 5):
            self._n[i] += 1
        for i in range(5):
            self._np[i] += self._dn[i]

        for i in range(1, 4):
            d = self._np[i] - self._n[i]
            if (d >= 1.0 and self._n[i + 1] - self._n[i] > 1) or (
                d <= -1.0 and self._n[i - 1] - self._n[i] < -1
            ):
                sign = 1 if d >= 0.0 else -1
                denom = self._n[i + 1] - self._n[i - 1]
                q_parabolic = self._q[i] + (sign / denom) * (
                    (self._n[i] - self._n[i - 1] + sign)
                    * (self._q[i + 1] - self._q[i])
                    / (self._n[i + 1] - self._n[i])
                    + (self._n[i + 1] - self._n[i] - sign)
                    * (self._q[i] - self._q[i - 1])
                    / (self._n[i] - self._n[i - 1])
                )
                if self._q[i - 1] < q_parabolic < self._q[i + 1]:
                    self._q[i] = q_parabolic
                else:
                    self._q[i] = self._q[i] + sign * (
                        self._q[i + sign] - self._q[i]
                    ) / (self._n[i + sign] - self._n[i])
                self._n[i] += sign

    def estimate(self) -> float | None:
        """Return current P^2 quantile estimate, or interpolated value for n < 5."""
        if self.count == 0:
            return None
        if self.count < 5:
            ordered = sorted(self._initial)
            idx = self.p * (len(ordered) - 1)
            lo = math.floor(idx)
            hi = math.ceil(idx)
            if lo == hi:
                return ordered[lo]
            frac = idx - lo
            return ordered[lo] * (1.0 - frac) + ordered[hi] * frac
        return self._q[2]


@dataclass
class StreamingETAEstimator:
    """Combines Welford online moments with P^2 P10/P50/P90 quantile tracking."""

    welford: WelfordStats = field(default_factory=WelfordStats)
    p10: P2QuantileEstimator = field(default_factory=lambda: P2QuantileEstimator(0.10))
    p50: P2QuantileEstimator = field(default_factory=lambda: P2QuantileEstimator(0.50))
    p90: P2QuantileEstimator = field(default_factory=lambda: P2QuantileEstimator(0.90))

    def add(self, eta_min: float) -> None:
        """Stream one arrival-time observation."""
        self.welford.update(eta_min)
        self.p10.update(eta_min)
        self.p50.update(eta_min)
        self.p90.update(eta_min)

    def add_many(self, values: list[float]) -> None:
        """Stream a sequence of arrival-time observations."""
        for value in values:
            self.add(value)

    def summarize(
        self,
        *,
        prior_p10: float | None = None,
        prior_p50: float | None = None,
        prior_p90: float | None = None,
        tick_minutes: int = 5,
    ) -> dict:
        """Produce discrete tick-aligned P10/P50/P90 and Welford statistics."""
        snap = lambda x: int(round(x / tick_minutes) * tick_minutes) if tick_minutes > 1 else int(round(x))
        n = self.welford.count
        if n >= 5:
            raw_p10 = self.p10.estimate()
            raw_p50 = self.p50.estimate()
            raw_p90 = self.p90.estimate()
            q10 = snap(raw_p10)
            q50 = max(q10, snap(raw_p50))
            q90 = max(q50, snap(raw_p90))
            method = "P2_WELFORD_STREAMING"
            fallback_used = False
        else:
            # Conservative fallback when sample history is sparse (< 5 observations).
            emp_p10 = self.p10.estimate()
            emp_p50 = self.p50.estimate()
            emp_p90 = self.p90.estimate()
            candidates_p10 = [v for v in (emp_p10, prior_p10) if v is not None]
            candidates_p50 = [v for v in (emp_p50, prior_p50) if v is not None]
            candidates_p90 = [v for v in (emp_p90, prior_p90) if v is not None]
            q10 = snap(min(candidates_p10)) if candidates_p10 else 0
            q50 = max(q10, snap(max(candidates_p50)) if candidates_p50 else q10)
            q90 = max(q50, snap(max(candidates_p90)) if candidates_p90 else q50)
            raw_p10 = float(emp_p10 if emp_p10 is not None else q10)
            raw_p50 = float(emp_p50 if emp_p50 is not None else q50)
            raw_p90 = float(emp_p90 if emp_p90 is not None else q90)
            method = "CONSERVATIVE_PRIOR"
            fallback_used = True

        return {
            "eta_p10": q10,
            "eta_p50": q50,
            "eta_p90": q90,
            "raw_p10": round(float(raw_p10), 2),
            "raw_p50": round(float(raw_p50), 2),
            "raw_p90": round(float(raw_p90), 2),
            "welford_mean": round(self.welford.mean, 2) if n > 0 else float(q50),
            "welford_variance": round(self.welford.variance, 2),
            "welford_std_dev": round(self.welford.std_dev, 2),
            "sample_count": n,
            "estimation_method": method,
            "conservative_fallback_used": fallback_used,
        }


def evaluate_offer_eta(offer: dict, tick_minutes: int = 5) -> dict:
    """Compute P10/P50/P90 and Welford moments for a supplier offer from its sample stream."""
    estimator = StreamingETAEstimator()
    samples = offer.get("eta_samples") or []
    estimator.add_many(samples)
    summary = estimator.summarize(
        prior_p10=offer.get("eta_p10"),
        prior_p50=offer.get("eta_p50"),
        prior_p90=offer.get("eta_p90"),
        tick_minutes=tick_minutes,
    )
    enriched = dict(offer)
    enriched["eta_p10"] = summary["eta_p10"]
    enriched["eta_p50"] = summary["eta_p50"]
    enriched["eta_p90"] = summary["eta_p90"]
    enriched["eta_stats"] = summary
    return enriched
