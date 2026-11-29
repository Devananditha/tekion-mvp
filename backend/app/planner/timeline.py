from __future__ import annotations
from bisect import bisect_right, bisect_left
from .model import DAY

INF = 10**9


class Timeline:
    """Busy-interval calendar for one resource. Shift hours repeat every working day;
    absences/outages are inserted as pre-blocked intervals. Supports gap-filling."""
    __slots__ = ("o", "c", "s", "e", "ids")

    def __init__(self, open_min: int, close_min: int, blocks=()):
        self.o, self.c = open_min, close_min
        self.s: list[int] = []
        self.e: list[int] = []
        self.ids: list[int] = []
        for a, b in sorted(blocks):
            self._ins(a, b, -1)

    def _ins(self, a, b, jid):
        i = bisect_left(self.s, a)
        self.s.insert(i, a); self.e.insert(i, b); self.ids.insert(i, jid)

    def next_fit(self, t: int, d: int, limit: int = INF) -> int:
        o, c, s, e = self.o, self.c, self.s, self.e
        if d > c - o:
            return INF
        while True:
            if t >= limit:
                return INF
            k, m = divmod(t, DAY)
            if m < o:
                t = k * DAY + o
            elif m + d > c:
                t = (k + 1) * DAY + o
                continue
            i = bisect_right(s, t)
            if i and e[i - 1] > t:
                t = e[i - 1]
                continue
            if i < len(s) and s[i] < t + d:
                t = e[i]
                continue
            hits = self.overlapping(t, t + d)
            if hits:
                t = max(end_hit for _, end_hit, _ in hits)
                continue
            return t

    def book(self, a: int, b: int, jid: int = 0):
        self._ins(a, b, jid)

    def unbook(self, a: int, b: int):
        i = bisect_left(self.s, a)
        if i < len(self.s) and self.s[i] == a and self.e[i] == b:
            del self.s[i], self.e[i], self.ids[i]

    def overlapping(self, a: int, b: int):
        """Busy intervals intersecting [a,b) as (start, end, jidx); jidx == -1 marks an absence/outage block."""
        s, e, ids = self.s, self.e, self.ids
        hi = bisect_left(s, b)
        return [(s[idx], e[idx], ids[idx]) for idx in range(hi) if e[idx] > a]

    def in_hours(self, a: int, d: int) -> bool:
        m = a % DAY
        return self.o <= m and m + d <= self.c

    def busy_minutes(self) -> int:
        return sum(b - a for a, b, j in zip(self.s, self.e, self.ids) if j != -1)
