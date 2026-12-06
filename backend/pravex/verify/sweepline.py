"""O(N log N) sweep-line interval overlap detector with fail-fast cap against adversarial DoS."""

from __future__ import annotations


def find_overlaps(
    intervals: list[tuple[int, int, str]],
    *,
    max_overlaps: int | None = 100,
) -> list[tuple[str, str, int]]:
    """
    Detect overlapping half-open intervals [start, end) on a single resource.
    End events (0) sort strictly before start events (1) at equal timestamps,
    guaranteeing back-to-back intervals [10, 20) and [20, 30) do not overlap.
    When `max_overlaps` is set, stops early so adversarial all-overlap inputs
    cannot trigger quadratic O(N^2) blowup.
    """
    events: list[tuple[int, int, str]] = []
    for start, end, op_id in intervals:
        if end < start:
            continue
        events.append((start, 1, op_id))
        events.append((end, 0, op_id))
    events.sort()

    active: set[str] = set()
    overlaps: list[tuple[str, str, int]] = []
    for timestamp, kind, op_id in events:
        if kind == 0:
            active.discard(op_id)
        else:
            if active:
                for other in sorted(active):
                    overlaps.append((other, op_id, timestamp))
                    if max_overlaps is not None and len(overlaps) >= max_overlaps:
                        return overlaps
            active.add(op_id)
    return overlaps
