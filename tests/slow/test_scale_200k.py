"""Slow scale test: 100 distinct rooftops x 2,000 ops = 200,000 ops planned & verified."""

from __future__ import annotations

import pytest
from benchmarks.scale_200k import _run_one_rooftop


@pytest.mark.slow
def test_200k_distinct_rooftops_end_to_end() -> None:
    for i in range(100):
        _, _, ok = _run_one_rooftop(i)
        assert ok
