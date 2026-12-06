"""Bootstrap confidence intervals for the headline numbers.

Days (or dealer groups) are the unit that is resampled: outcomes within a day are correlated, so resampling
individual promises would make the intervals look narrower than the evidence supports.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from typing import Any


def bootstrap(units: Sequence[Any], stat: Callable[[Sequence[Any]], float], *, n: int = 4000, seed: int = 7, level: float = 0.95) -> tuple[float, float]:
    """Percentile interval of ``stat`` over ``n`` resamples of ``units`` with replacement."""
    rng = random.Random(seed)
    k = len(units)
    vals = sorted(stat([units[rng.randrange(k)] for _ in range(k)]) for _ in range(n))
    a = (1 - level) / 2
    return vals[int(a * n)], vals[min(n - 1, int((1 - a) * n))]


def ratio_of_sums(num: str, den: str) -> Callable[[Sequence[dict]], float]:
    """e.g. share of breaks prevented = 1 - sum(pravex) / sum(advisor), resampled by day."""

    def f(rows: Sequence[dict]) -> float:
        d = sum(r[den] for r in rows)
        return sum(r[num] for r in rows) / d if d else 0.0

    return f


def ci_pct(units: Sequence[Any], stat: Callable[[Sequence[Any]], float], **kw: Any) -> list[float]:
    lo, hi = bootstrap(units, stat, **kw)
    return [round(100 * lo, 1), round(100 * hi, 1)]
