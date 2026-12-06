"""Import open repair orders from whatever a dealer's system exports.

Dealers export the same facts in very different shapes: comma, semicolon or tab separated text, UTF-16 from
Excel, JSON, or an .xlsx workbook; "RO Number" or "ro_id"; "17:00", "5 PM", "1700" or "04/12/2026 17:00";
"1.5h", "1:30" or "90 min"; a title row above the header and a totals row below it. This module reads all of
that into PRAVEX's typed model without ever raising on a bad row:

* every row ends in exactly one bucket: accepted, quarantined (with a reason a person can act on),
  skipped (closed work, a summary row, a blank line) or a duplicate of an earlier line;
* nothing is guessed silently: anything inferred (a skill read from the job text, a missing VIN, a promise
  that is already past) is listed as a warning on that row;
* the parser only reads. Loading the result into the workshop goes through the Promise Kernel.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from datetime import time as dtime
from difflib import get_close_matches
from typing import Any

from pravex.domain.models import Operation, RepairOrder
from pravex.logging import tokenize_pii

MAX_BYTES = 2_000_000
MAX_ROWS = 5_000
MAX_PROMISE_DAYS = 14
DAY = 1440


def _w(words: str) -> tuple[str, ...]:
    return tuple(words.split("|"))


_TOKEN = {
    "nbr": "number", "num": "number", "no": "number", "#": "number", "id": "number",
    "hr": "hours", "hrs": "hours", "h": "hours", "min": "minutes", "mins": "minutes", "mts": "minutes",
    "est": "estimated", "std": "standard", "desc": "description", "descr": "description",
    "cust": "customer", "veh": "vehicle", "appt": "appointment", "promised": "promise", "labour": "labor",
}  # fmt: skip


def _norm(h: str) -> str:
    """Header text to canonical words: 'R.O. #' -> 'ro number', 'Est. Labor (hrs)' -> 'estimated labor hours'."""
    h = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", h)  # camelCase keys from JSON exports
    h = h.lower().replace(".", "").replace("_", " ").replace("#", " # ").replace("?", " ")
    words = re.sub(r"[^a-z0-9#]+", " ", h).split()
    return " ".join(_TOKEN.get(w, w) for w in words)


# ------------------------------------------------------------------ column names seen in dealer exports
_ALIASES: dict[str, tuple[str, ...]] = {
    "ro_id": _w(
        "ro id|ro|ro no|ro number|ro num|ro #|repair order|repair order number|repair order no|"
        "order number|order no|work order|wo|wo number|job card|job card no|jobcard|ticket"
    ),
    "line": _w("line|line no|line number|op|op code|operation|operation code|labor op|labour op|op id|job no|job number|job line"),
    "job": _w(
        "job|description|job description|operation description|labor description|labour description|"
        "complaint|concern|service|work|work description|task|correction|service description"
    ),
    "promise": _w(
        "promise|promise time|promised|promised time|promise date|promised date|promised by|due|due time|"
        "due at|due by|eta|ready by|ready time|delivery time|delivery|commit time|promised delivery|"
        "promise datetime|promise min|promise minutes|promise minute"
    ),
    "duration": _w(
        "duration|duration min|duration mins|minutes|mins|time|book time|booked time|labor time|"
        "labour time|labor hours|labour hours|hours|hrs|flat rate|flat rate hours|sold hours|"
        "estimated time|est time|allowed time|std time|standard time|duration min|estimated labor|estimated labor hours|labor"
    ),
    "skill": _w("skill|skill required|required skill|tech skill|skill code|specialty|speciality|trade|category|skill level"),
    "priority": _w("priority|prio|waiter|waiting|customer waiting|wait|appointment type|drop off|visit type|customer type|type"),
    "vin": _w("vin|vin number|chassis|chassis no|chassis number|vehicle id|frame number"),
    "vehicle": _w("vehicle|model|make model|vehicle model|car|year make model|ymm|vehicle description"),
    "status": _w("status|ro status|line status|job status|state|stage"),
    "weight": _w("weight|vehicle weight|gvw|kerb weight|curb weight|weight kg|weight lbs"),
    "date": _w("date|service date|open date|ro date|opened|check in|check in date|arrival date"),
}
_LOOKUP: dict[str, str] = {}
for _field, _al in _ALIASES.items():
    for _a in (_field.replace("_", " "), *_al):
        _LOOKUP.setdefault(_norm(_a), _field)
_REQUIRED = ("ro_id", "promise", "duration")

# ------------------------------------------------------------------ skills: the planner's vocabulary
SKILL_BAY = {"general": "general", "diagnostics": "general", "electrical": "general", "alignment": "alignment", "ev": "ev", "transmission": "heavy"}
SKILL_CERT = {"ev": "ev_hv"}
_SKILL_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("ev", _w("bev|phev|hev|xev|ev|hv|high voltage|hybrid|electric vehicle|battery pack|traction battery|e motor|charging port")),
    ("transmission", _w("trans|trns|tran|transmission|gearbox|clutch|transaxle|differential|drivetrain|cvt|dsg")),
    ("alignment", _w("algn|aln|alignment|align|wheel alignment|tracking|steering geometry")),
    (
        "electrical",
        _w("elec|elect|elc|electrical|electric|wiring|starter|alternator|headlight|window regulator|fuse|infotainment|battery|sensor|ecu|lamp|bulb"),
    ),
    (
        "diagnostics",
        _w("dx|diagnostic|diagnostics|diagnosis|diag|check engine|noise|warning light|fault|drivability|inspection|inspect|investigate"),
    ),
    (
        "general",
        _w("gen|gnrl|maint|general|maintenance|service|oil|filter|brake|brakes|tyre|tire|rotation|wiper|fluid|pm|lube|mechanical|mech|a|b|c|basic"),
    ),
]
_SKILL_ALIAS = {w: s for s, words in _SKILL_WORDS for w in words}

_WAITER = _w("waiter|waiting|wait|w|yes|y|true|1|customer waiting|waits|express|urgent|high|critical|asap|rush")
_DROP = _w("drop off|dropoff|drop|d|no|n|false|0|normal|standard|low|medium|regular|appointment|appt|leave|loaner|shuttle|rental")
_CLOSED = _w("closed|complete|completed|done|finished|invoiced|cashiered|delivered|picked up|posted|void|cancelled|canceled")
_SUMMARY = _w("total|totals|grand total|sum|count|subtotal|sub total|end of report|report total")


@dataclass
class RowOutcome:
    row: int
    outcome: str  # accepted | quarantined | skipped | duplicate
    reason: str = ""
    warnings: list[str] = field(default_factory=list)
    ro_id: str | None = None
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass
class ImportReport:
    file_format: str
    columns: dict[str, str]
    rows: list[RowOutcome]
    repair_orders: list[RepairOrder]
    operations: list[Operation]
    problems: list[str]

    def counts(self) -> dict[str, int]:
        c = Counter(r.outcome for r in self.rows)
        return {k: c.get(k, 0) for k in ("accepted", "quarantined", "skipped", "duplicate")}

    def as_dict(self, limit: int = 200) -> dict[str, Any]:
        return {
            "file_format": self.file_format,
            "columns": self.columns,
            "counts": self.counts() | {"repair_orders": len(self.repair_orders), "jobs": len(self.operations)},
            "problems": self.problems,
            "rows": [
                {"row": r.row, "outcome": r.outcome, "ro_id": r.ro_id, "reason": r.reason, "warnings": r.warnings}
                for r in self.rows
                if r.outcome != "accepted" or r.warnings
            ][:limit],
        }


# ------------------------------------------------------------------ reading the file into a grid
def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if len(data) > 4 and data[1:4:2] == b"\x00\x00" and data[0:4:2] != b"\x00\x00":
        return data.decode("utf-16-le", errors="replace")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _grid_from_text(text: str) -> tuple[str, list[list[str]]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    best, best_score = ",", -1.0
    for d in (",", ";", "\t", "|"):
        counts = [ln.count(d) for ln in lines[:40] if ln.strip()]
        if not counts:
            continue
        common = Counter(counts).most_common(1)[0]
        score = common[0] * common[1] if common[0] > 0 else 0
        if score > best_score:
            best, best_score = d, score
    rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=best))
    name = {",": "csv", ";": "csv (semicolon)", "\t": "tab-separated", "|": "pipe-separated"}[best]
    return name, rows


def _flat(rec: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """{"promise": {"date": .., "time": ..}} -> {"promise date": .., "promise time": ..}"""
    out: dict[str, Any] = {}
    for k, v in rec.items():
        key = f"{prefix} {k}".strip()
        if isinstance(v, dict):
            out.update(_flat(v, key))
        else:
            out[key] = v
    return out


def _record_lists(obj: Any, depth: int = 0) -> list[list[Any]]:
    """Every list of records anywhere in the document ({"data": {"items": [...]}} included)."""
    if depth > 5:
        return []
    if isinstance(obj, list):
        found = [obj] if obj and all(isinstance(x, dict) for x in obj) else []
        return found + [r for x in obj if isinstance(x, (dict, list)) for r in _record_lists(x, depth + 1)]
    if isinstance(obj, dict):
        return [r for v in obj.values() for r in _record_lists(v, depth + 1)]
    return []


def _grid_from_json(obj: Any) -> list[list[str]]:
    lists = _record_lists(obj)
    if lists:
        obj = max(lists, key=len)
    elif isinstance(obj, dict):
        obj = [obj]
    if not isinstance(obj, list):
        raise ValueError("JSON must hold a list of records")
    recs = [_flat(r) for r in obj if isinstance(r, dict)]
    keys: list[str] = []
    for r in recs:
        for k in r:
            if k not in keys:
                keys.append(k)
    return [keys] + [["" if r.get(k) is None else str(r.get(k)) for k in keys] for r in recs]


def _grid_from_xlsx(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook  # imported here so CSV and JSON imports never load it

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    out: list[list[str]] = []
    for row in ws.iter_rows(values_only=True):
        cells = []
        for v in row:
            if v is None:
                cells.append("")
            elif isinstance(v, datetime):
                cells.append(v.strftime("%Y-%m-%d %H:%M"))
            elif isinstance(v, dtime):
                cells.append(v.strftime("%H:%M"))
            elif isinstance(v, float) and v.is_integer():
                cells.append(str(int(v)))
            else:
                cells.append(str(v))
        out.append(cells)
        if len(out) > MAX_ROWS + 20:
            break
    wb.close()
    return out


def read_grid(data: bytes, filename: str = "") -> tuple[str, list[list[str]]]:
    name = filename.lower()
    if data[:2] == b"PK" or name.endswith((".xlsx", ".xlsm")):
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise ValueError("the file looks like a workbook but is not a valid .xlsx")
        return "xlsx", _grid_from_xlsx(data)
    text = _decode(data)
    stripped = text.lstrip()
    if name.endswith(".json") or stripped[:1] in ("[", "{"):
        try:
            return "json", _grid_from_json(json.loads(stripped))
        except json.JSONDecodeError:
            if name.endswith(".json"):
                raise ValueError("the JSON is not valid") from None
    return _grid_from_text(text)


# ------------------------------------------------------------------ header detection
_NOT_A_DURATION = {"in", "out", "start", "started", "end", "ended", "clock", "punch", "actual", "actuals", "elapsed"}


def _contained_field(h: str) -> str | None:
    """Fallback for headers no alias names exactly ('Time needed', 'Op Description'): the alias whose words all
    appear in the header, preferring one that ends on the header's last word (its head noun), then the longest."""
    words = _norm(h).split()
    if not words:
        return None
    clocked = bool(set(words) & _NOT_A_DURATION)
    best: tuple[int, int, str] | None = None
    for alias, f in _LOOKUP.items():
        if clocked and f == "duration":
            continue  # 'Time In', 'Clock Out': a moment, not a length of work
        aw = alias.split()
        if all(w in words for w in aw):
            key = (int(aw[-1] == words[-1]), len(aw), f)
            if best is None or key[:2] > best[:2]:
                best = key
    return best[2] if best else None


def _header_strength(cell: str) -> tuple[str | None, float]:
    """The field a header names, and how sure: 1.0 known name, 0.8 near spelling, 0.6 contains a known name."""
    n = _norm(cell)
    if not n:
        return None, 0.0
    if n in _LOOKUP:
        return _LOOKUP[n], 1.0
    close = get_close_matches(n, list(_LOOKUP), n=1, cutoff=0.86)
    if close:
        return _LOOKUP[close[0]], 0.8
    f = _contained_field(cell)
    return (f, 0.6) if f else (None, 0.0)


def _find_header(grid: list[list[str]]) -> int:
    """The header is the row, among the first 15, that best names the columns; failing that, the first row of
    short text labels directly above a row that holds data."""
    best_i, best_score = -1, 0.0
    for i, row in enumerate(grid[:15]):
        named: dict[str, float] = {}
        for cell in row:
            if re.search(r"\d", cell or ""):
                continue  # header labels rarely hold digits; data cells ("70 min", "RO-005") nearly always do
            f, h = _header_strength(cell)
            if f and h > named.get(f, 0):
                named[f] = h
        score = sum(named.values()) + sum(named.get(f, 0) for f in _REQUIRED)
        if score > best_score:
            best_i, best_score = i, score
    if best_score >= 3:
        return best_i
    for i, row in enumerate(grid[:15]):
        cells = [c.strip() for c in row if c and c.strip()]
        nxt = grid[i + 1] if i + 1 < len(grid) else []
        if len(cells) >= 3 and all(not re.search(r"\d", c) for c in cells) and sum(1 for c in nxt if c and c.strip()) >= 3:
            return i
    return best_i


# ------------------------------------------------------------------ what the values in a column look like
_NOT_A_COLUMN_WE_USE = _w(
    "mileage|odometer|odo|km|kms|miles|phone|mobile|email|name|advisor|technician|tech|bay|notes|note|comment|comments|"
    "remarks|amount|price|cost|total|invoice|tax|zip|pin|postcode|address|city|labor rate|rate|parts|tag|key|hat"
)
# columns that hold people's details: never read as the job text, so a name or phone number is never stored
_PERSONAL = set(_w("name|phone|mobile|email|address|contact|owner|advisor|technician|tech|driver"))
_STATUS_WORDS = (
    set(_CLOSED)
    | set(_w("open|opened|in progress|wip|work in progress|on hold|hold|pending|waiting parts|parts on order|ready"))
    | set(_w("dispatched|new|started|active|queued|scheduled|assigned|not started"))
)
_CLOCK_RE = re.compile(r"\b\d{1,2}([:.]\d{2})?\s*[ap]\.?m\b|\b([01]?\d|2[0-3])[:h][0-5]\d\b")
_DATE_RE = re.compile(
    r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|[a-z]{3}[a-z]*[ -]\d{1,2},?[ -]\d{2,4}"
    r"|\d{1,2}[ -][a-z]{3}[a-z]*[ -,]*(?:\d{4}|\d{2}(?![\d:.h]|\s*[ap]\.?m))"
    r"|\b\d{1,2}[ -](jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"
)
_DUR_TEXT_RE = re.compile(r"^\d+([.,]\d+)?\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes)\.?(\s*\d+\s*(m|min|mins)?)?$")


def _is_clock(v: str) -> bool:
    s = v.lower()
    if s in ("eod", "end of day", "noon", "midday", "close", "cob"):
        return True
    if _DATE_RE.search(s):
        return True
    m = _CLOCK_RE.search(s)
    if m:
        if "m" in m.group(0):  # am / pm
            return True
        return 6 <= int(re.split(r"[:h]", m.group(0))[0]) <= 23
    m2 = re.fullmatch(r"(\d{2})(\d{2})", s)
    return bool(m2 and 6 <= int(m2.group(1)) <= 22 and int(m2.group(2)) < 60)


def _is_duration(v: str) -> bool:
    s = v.lower().strip()
    if _DUR_TEXT_RE.match(s):
        return True
    m = re.fullmatch(r"(\d{1,2}):([0-5]\d)", s)
    if m:
        return int(m.group(1)) <= 5
    x = _num(s)
    return x is not None and (0 < x <= 12 or 5 <= x <= 600)


def _profile(values: list[str]) -> dict[str, float]:
    vals = [v.strip() for v in values if v and v.strip()][:300]
    if not vals:
        return {}
    n = len(vals)
    low = [v.lower() for v in vals]
    distinct = len(set(low))
    words = [len(v.split()) for v in vals]
    yes_no = set(_WAITER) | set(_DROP) | {"drop-off", "dropped off", "waiting customer", "wait/drop"}
    p = {
        "promise": sum(_is_clock(v) for v in low) / n,
        # a handful of small whole numbers (1, 2, 3) is a priority or a count, not a list of book times
        "duration": 0.0 if all(re.fullmatch(r"[1-5]", v) for v in low) else sum(_is_duration(v) for v in low) / n,
        "priority": (sum(re.sub(r"\s+", " ", v.replace("-", " ")) in yes_no or v.startswith(("wait", "drop")) for v in low) / n) if distinct <= 8 else 0.0,
        "skill": (sum(_norm(v) in _SKILL_ALIAS for v in low) / n) if distinct <= 20 else 0.0,
        "status": (sum(any(v == w or v.startswith(w) for w in _STATUS_WORDS) for v in low) / n) if distinct <= 15 else 0.0,
        "vin": sum(bool(re.fullmatch(r"[a-hj-npr-z0-9]{17}", v)) for v in low) / n,
        "ro_id": (sum(bool(re.fullmatch(r"[a-z0-9][a-z0-9/_.#-]{1,19}", v)) and bool(re.search(r"\d", v)) and len(v) != 17 for v in low) / n)
        if distinct / n >= 0.15
        else 0.0,
        "job": sum(bool(re.search(r"[a-z]{3}", v)) and w >= 2 for v, w in zip(low, words, strict=True)) / n,
        "date_only": sum(bool(_DATE_RE.search(v)) and not _CLOCK_RE.search(v) for v in low) / n,
        "time_only": sum(bool(_CLOCK_RE.search(v)) and not _DATE_RE.search(v) for v in low) / n,
        "avg_words": sum(words) / n,
    }
    return p


_PROFILED = ("ro_id", "promise", "duration", "priority", "skill", "status", "vin")


def _assign_columns(header: list[str], body: list[list[str]]) -> dict[int, str]:
    """Decide what each column holds from its header and from its values together. A header alone cannot
    assign a column whose values contradict it, and values alone can assign a column with an unknown header."""
    ncol = max([len(header)] + [len(r) for r in body[:300]])
    cols = [[r[j] if j < len(r) else "" for r in body[:300]] for j in range(ncol)]
    profiles = [_profile(c) for c in cols]
    cands: list[tuple[float, int, str]] = []
    for j in range(ncol):
        h_text = header[j] if j < len(header) else ""
        skip = bool(set(_norm(h_text).split()) & set(_NOT_A_COLUMN_WE_USE)) and _header_strength(h_text)[1] < 1.0
        f_h, h = _header_strength(h_text)
        pr = profiles[j]
        if not pr:
            if f_h and h >= 0.8:
                cands.append((h, j, f_h))
            continue
        # only distinctive values contradict a header: a column of plain numbers could be many things
        other_best = max((pr.get(f, 0.0) for f in ("promise", "vin", "priority", "skill", "status") if f != f_h), default=0.0)
        for f in _PROFILED:
            v = pr.get(f, 0.0)
            hh = h if f_h == f else 0.0
            if hh >= 0.8 and (v >= 0.3 or other_best < 0.7):
                cands.append((hh + 1.5 * v - 0.001 * j, j, f))  # a known header name, values not contradicting it
            elif hh >= 0.6 and v >= 0.3:
                cands.append((hh + 1.5 * v - 0.001 * j, j, f))
            elif hh == 0.0 and v >= 0.7 and not (skip and f in ("ro_id", "duration", "vin")):
                cands.append((1.5 * v - 0.01 * j, j, f))
        if f_h and f_h not in _PROFILED and h >= 0.6:
            ok = f_h != "job" or pr.get("job", 0) >= 0.3
            if ok:
                cands.append((h + 0.5, j, f_h))
    # the three columns an import cannot do without are chosen together: the best-scoring combination of
    # distinct columns, so one strong guess (a column of 4-digit times read as RO numbers) cannot starve another
    top: dict[str, list[tuple[float, int, str] | None]] = {f: list(sorted([c for c in cands if c[2] == f], key=lambda c: -c[0])[:3]) for f in _REQUIRED}
    best_combo: tuple[float, dict[int, str]] = (-1.0, {})
    none: list[tuple[float, int, str] | None] = [None]
    for a in top["ro_id"] or none:
        for b in top["promise"] or none:
            for c in top["duration"] or none:
                picks = [x for x in (a, b, c) if x is not None]
                if len({x[1] for x in picks}) < len(picks):
                    continue
                total = sum(x[0] for x in picks) + 10 * len(picks)
                if total > best_combo[0]:
                    best_combo = (total, {x[1]: x[2] for x in picks})
    out: dict[int, str] = dict(best_combo[1])
    cands.sort(key=lambda c: -c[0])
    for _, j, f in cands:
        if j not in out and f not in out.values():
            out[j] = f
    if "job" not in out.values():  # the job text: the wordiest column nobody else claimed
        free = [
            (profiles[j].get("avg_words", 0), -j, j)
            for j in range(ncol)
            if j not in out and profiles[j].get("job", 0) >= 0.7 and not (j < len(header) and set(_norm(header[j]).split()) & _PERSONAL)
        ]
        if free:
            out[max(free)[2]] = "job"
    return out


# ------------------------------------------------------------------ value parsers (return None when unreadable)
def _num(s: str) -> float | None:
    s = s.strip().replace(" ", "")
    if not s:
        return None
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"-?\d+,\d+", s):
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_duration(raw: str, hours: bool = False) -> int | None:
    """Minutes. Text with a unit ("1.5h", "90 min", "1h30", "1:30") is read as written; a bare number is read in
    the column's unit, which the caller decides once for the whole column (see ``duration_unit_is_hours``)."""
    s = raw.strip().lower()
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", s)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*h(?:rs?|ours?)?\.?\s*(?:(\d+)\s*(?:m(?:in(?:s|utes?)?)?\.?)?)?", s)
    if m:
        h = _num(m.group(1)) or 0.0
        return round(h * 60 + (int(m.group(2)) if m.group(2) else 0))
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*m(?:in(?:s|utes?)?)?\.?", s)
    if m:
        v = _num(m.group(1))
        return round(v) if v is not None else None
    v = _num(s)
    if v is None:
        return None
    return round(v * 60) if hours else round(v)


def duration_unit_is_hours(header: str, values: list[str]) -> bool:
    """A column says its unit ("Labor Hours", "Duration (min)"), or its numbers do: book times in hours are
    small (0.3 to 8), book times in minutes are not."""
    h = _norm(header)
    if re.search(r"\bmin", h):
        return False
    if re.search(r"\b(hours?|hrs?|h|flat rate|sold)\b", h):
        return True
    nums = [x for x in (_num(v) for v in values if re.fullmatch(r"\s*-?[\d.,]+\s*", v or "")) if x is not None and x > 0]
    if not nums:
        return False
    nums.sort()
    median = nums[len(nums) // 2]
    return median <= 10


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _parse_date(s: str, day_first: bool = True) -> date | None:
    s = s.strip()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
        if a > 12:
            day_, mon = a, b
        elif b > 12:
            day_, mon = b, a
        else:
            day_, mon = (a, b) if day_first else (b, a)
        try:
            return date(y, mon, day_)
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})[ -]([a-z]{3})[a-z]*[ -,]*(\d{4}|\d{2}(?![\d:.h]|\s*[ap]\.?m))", s.lower())
    if m and m.group(2) in _MONTHS:
        y = int(m.group(3))
        y += 2000 if y < 100 else 0
        try:
            return date(y, _MONTHS[m.group(2)], int(m.group(1)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[ -]([a-z]{3})[a-z]*\b(?![ -,]*(?:\d{4}|\d{2}(?![\d:.h]|\s*[ap]\.?m)))", s.lower())
    if m and m.group(2) in _MONTHS:  # "Thu 4 Dec": no year, so the current one
        try:
            return date(date.today().year, _MONTHS[m.group(2)], int(m.group(1)))
        except ValueError:
            return None
    m = re.search(r"([a-z]{3})[a-z]*[ -](\d{1,2}),?[ -](\d{2,4})", s.lower())
    if m and m.group(1) in _MONTHS:
        y = int(m.group(3))
        y += 2000 if y < 100 else 0
        try:
            return date(y, _MONTHS[m.group(1)], int(m.group(2)))
        except ValueError:
            return None
    return None


def _date_order(values: list[str]) -> bool:
    """Day-first unless the file says otherwise; when every date is ambiguous (12/04 and 12/05), pick the order
    that keeps the file's dates closest together, because an export covers a few days, not a few months."""
    votes = 0
    for v in values:
        m = re.search(r"(?<!\d)(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}", v or "")
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            votes += 1 if a > 12 else (-1 if b > 12 else 0)
    if votes:
        return votes > 0

    def spread(day_first: bool) -> int:
        ds = [d for d in (_parse_date(v, day_first) for v in values if v) if d]
        return (max(ds) - min(ds)).days if ds else 0

    return spread(True) <= spread(False)


def parse_clock(raw: str, close_min: int = 1080, day_first: bool = True) -> tuple[int | None, date | None]:
    """Minutes after midnight, and the date if one was given."""
    s = raw.strip().lower()
    if re.fullmatch(r"\d{1,2}[.h]\d{2}\s*(am|pm|a\.m\.|p\.m\.)?", s):
        s = re.sub(r"(\d)[.h](\d)", r"\1:\2", s, count=1)
    if not s:
        return None, None
    if s in _w("eod|end of day|close|closing|cob|today eod|by close"):
        return close_min, None
    if s in ("noon", "midday"):
        return 720, None
    d = _parse_date(s, day_first)
    rest = s
    if d is not None:
        rest = re.sub(
            r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|[a-z]{3}[a-z]*[ -]\d{1,2},?[ -]\d{2,4}"
            r"|\d{1,2}[ -][a-z]{3}[a-z]*[ -,]*(?:\d{4}|\d{2}(?![\d:.h]|\s*[ap]\.?m))"
            r"|\b\d{1,2}[ -](jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b",
            " ",
            s,
        )
        rest = rest.replace("t", " ", 1) if re.match(r"\s*t\d", rest) else rest
    rest = re.sub(r"(z|[+-]\d{2}:?\d{2})$", "", rest.strip()).strip()
    m = re.search(r"(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*([ap])\.?\s*m\.?\b", rest)
    if m:
        h, mi = int(m.group(1)) % 12, int(m.group(2) or 0)
        h += 12 if m.group(3) == "p" else 0
        return (h * 60 + mi if h < 24 and mi < 60 else None), d
    m = re.search(r"\b(\d{1,2}):(\d{2})(?::\d{2})?\b", rest)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        return (h * 60 + mi if h < 24 and mi < 60 else None), d
    m = re.fullmatch(r"(\d{3,4})", rest.strip())
    if m and d is None:
        v = int(m.group(1))
        h, mi = divmod(v, 100)
        if 0 <= h < 24 and mi < 60 and v >= 100:
            # 1700 reads as a clock; a plain minutes-after-midnight value is accepted only when it cannot be a clock
            return h * 60 + mi, None
        if 0 <= v < DAY:
            return v, None
        return None, None
    m = re.fullmatch(r"(\d{1,2})", rest.strip())
    if m and d is None and 6 <= int(m.group(1)) <= 21:
        return int(m.group(1)) * 60, None
    if d is not None and not rest.strip():
        return close_min, d  # a date with no time: by close that day
    return None, d


def parse_priority(raw: str, yes_no_column: bool = False) -> tuple[int, bool] | None:
    """(priority, waiter). In a 'Waiter?' column 1 means yes; in a 'Priority' column 3 is high and 1 is low."""
    s = re.sub(r"\s+", " ", raw.strip().lower().replace("-", " "))
    if not s:
        return None
    v = _num(s)
    if v is not None and not yes_no_column and 1 <= v <= 10:
        return int(v), int(v) >= 3
    if s in _WAITER or s.startswith("wait"):
        return 3, True
    if s in _DROP or s.startswith("drop"):
        return 1, False
    if s in ("p1", "priority 1"):
        return 3, True
    if s in ("p2", "p3", "priority 2", "priority 3"):
        return 1, False
    return None


def infer_skill(raw: str, job: str, known: set[str]) -> tuple[str, str | None]:
    """(skill, warning). A given skill wins; otherwise the job text decides; otherwise general."""
    s = _norm(raw)
    if s:
        if s in known:
            return s, None
        if s in _SKILL_ALIAS:
            return _SKILL_ALIAS[s], None
        close = get_close_matches(s, list(known | set(_SKILL_ALIAS)), n=1, cutoff=0.8)
        if close:
            return (_SKILL_ALIAS.get(close[0], close[0])), None
        return s, f"no technician here has the skill '{raw.strip()}'" if known else None
    text = f" {_norm(job)} "
    for skill, words in _SKILL_WORDS:
        if skill == "general":
            continue
        if any(f" {w} " in text for w in words):
            return skill, f"skill read from the job text: {skill}"
    return "general", ("skill not given; general assumed" if job.strip() == "" else None)


def parse_weight(raw: str) -> int | None:
    s = raw.strip().lower()
    if not s:
        return None
    lbs = "lb" in s
    v = _num(re.sub(r"[a-z ]", "", s))
    if v is None:
        return None
    kg = v * 0.4536 if lbs or v > 4000 else v
    return int(min(25000, max(500, kg)))


# ------------------------------------------------------------------ the import
def parse_dealer_export(
    data: bytes,
    filename: str = "",
    *,
    tenant_id: str,
    hmac_key: str,
    known_skills: set[str] | None = None,
    close_min: int = 1080,
    now_min: int = 480,
    existing_ro_ids: set[str] | None = None,
    service_date: date | None = None,
) -> ImportReport:
    known = set(known_skills or SKILL_BAY)
    existing = existing_ro_ids or set()
    problems: list[str] = []
    if len(data) > MAX_BYTES:
        return ImportReport("unknown", {}, [], [], [], [f"file is larger than {MAX_BYTES // 1_000_000} MB"])
    if not data.strip():
        return ImportReport("unknown", {}, [], [], [], ["the file is empty"])
    try:
        fmt, grid = read_grid(data, filename)
    except (ValueError, KeyError, zipfile.BadZipFile, OSError) as exc:
        return ImportReport("unknown", {}, [], [], [], [f"could not read the file: {exc}"])
    except ImportError:
        return ImportReport("xlsx", {}, [], [], [], ["reading .xlsx needs the openpyxl package"])
    hi = _find_header(grid)
    header = [(c or "").strip() for c in grid[hi]] if hi >= 0 else []
    body = grid[hi + 1 : hi + 1 + MAX_ROWS]
    filled = [c for c in header if c]
    if hi >= 0 and filled and sum(bool(re.search(r"\d", c)) for c in filled) * 2 >= len(filled):
        # the best "header" is itself data: the file has no header row, so every row is data
        header = [""] * len(grid[hi])
        body = grid[hi : hi + MAX_ROWS]
        hi -= 1
        problems.append("no header row; columns were recognised from their values")
    cols = _assign_columns(header, body) if body else {}
    missing = [f for f in _REQUIRED if f not in cols.values()]
    if not body or missing:
        return ImportReport(fmt, {}, [], [], [], [f"no column found for: {', '.join(m.replace('_', ' ') for m in missing)}"])
    if len(grid) - hi - 1 > MAX_ROWS:
        problems.append(f"only the first {MAX_ROWS} rows were read")
    by_field = {f: j for j, f in cols.items()}

    def raw(row: list[str], j: int | None) -> str:
        return (row[j] or "").strip() if j is not None and j < len(row) else ""

    # a promise split over a date column and a time column ("Promised Date", "Promised Time") is read as one
    pj = by_field["promise"]
    p_prof = _profile([raw(r, pj) for r in body])
    time_j: int | None = None
    if p_prof.get("date_only", 0) >= 0.7:
        for j in range(len(header)):
            if j in cols and cols[j] != "date":
                continue
            tp = _profile([raw(r, j) for r in body])
            if tp.get("time_only", 0) >= 0.7:
                time_j = j
                break
    colmap = {(header[j] if j < len(header) and header[j] else f"column {j + 1}"): f for j, f in cols.items()}
    if time_j is not None:
        colmap[header[time_j] or f"column {time_j + 1}"] = "promise (time)"

    def cell(row: list[str], f: str) -> str:
        v = raw(row, by_field.get(f))
        if f == "promise" and time_j is not None:
            t = raw(row, time_j)
            return f"{v} {t}".strip() if v else ""
        return v

    # file-level conventions: date order, the day the export describes, the unit of the duration column
    date_texts = [cell(row, f) for row in body for f in ("promise", "date")]
    day_first = _date_order(date_texts)
    dates = []
    for row in body:
        for f in ("promise", "date"):
            d = _parse_date(cell(row, f), day_first) if cell(row, f) else None
            if d:
                dates.append(d)
    day0 = service_date or (Counter(dates).most_common(1)[0][0] if dates else None)
    header_of = {f: (header[j] if j < len(header) else "") for j, f in cols.items()}
    prio_yes_no = "priority" in by_field and bool({"wait", "waiter", "waiting", "waits"} & set(_norm(header_of["priority"]).split()))
    promise_in_minutes = "minutes" in _norm(header_of["promise"]).split()
    dur_hours = duration_unit_is_hours(header_of["duration"], [cell(row, "duration") for row in body])
    if dur_hours:
        problems.append("plain numbers in the duration column were read as hours")

    outcomes: list[RowOutcome] = []
    seen_lines: dict[tuple[str, str, int], int] = {}
    ro_promise: dict[str, int] = {}
    ro_info: dict[str, dict[str, Any]] = {}
    ops: list[Operation] = []
    for k, row in enumerate(body, start=hi + 2):
        if not any((c or "").strip() for c in row):
            outcomes.append(RowOutcome(k, "skipped", "blank line"))
            continue
        filled_cells = [c.strip() for c in row if c and c.strip()]
        if k == hi + 2 and filled_cells and sum(bool(re.fullmatch(r"\(.*\)|#|-+|=+", c)) for c in filled_cells) * 2 >= len(filled_cells):
            outcomes.append(RowOutcome(k, "skipped", "units row under the header"))
            continue
        ro = cell(row, "ro_id")
        first = _norm(next((c for c in row if (c or "").strip()), ""))
        if first in _SUMMARY or any(first.startswith(w + " ") for w in _SUMMARY) or _norm(ro) in _SUMMARY:
            outcomes.append(RowOutcome(k, "skipped", "summary row"))
            continue
        status = _norm(cell(row, "status"))
        if status and any(status == w or status.startswith(w) for w in _CLOSED):
            outcomes.append(RowOutcome(k, "skipped", f"work already {status}", ro_id=ro or None))
            continue
        warn: list[str] = []
        reasons: list[str] = []
        ro_clean = re.sub(r"\s+", "", ro)[:64]
        if not ro_clean:
            reasons.append("no repair order number")
        elif ro_clean in existing:
            outcomes.append(RowOutcome(k, "quarantined", "this repair order is already open in the workshop", ro_id=ro_clean))
            continue
        dur_raw = cell(row, "duration")
        dur = parse_duration(dur_raw, dur_hours) if dur_raw else None
        if dur_raw == "":
            reasons.append("no duration")
        elif dur is None:
            reasons.append(f"duration '{dur_raw}' is not a time")
        elif dur <= 0:
            reasons.append(f"duration '{dur_raw}' is not positive")
        elif dur > DAY:
            reasons.append(f"duration '{dur_raw}' is longer than a day")
        p_raw = cell(row, "promise")
        promise: int | None
        pdate: date | None
        if promise_in_minutes and re.fullmatch(r"\d{1,5}", p_raw):
            promise, pdate = int(p_raw), None  # PRAVEX's own export: minutes after midnight
        else:
            promise, pdate = parse_clock(p_raw, close_min, day_first) if p_raw else (None, None)
        if p_raw == "":
            reasons.append("no promise time")
        elif promise is None:
            reasons.append(f"promise '{p_raw}' is not a time")
        else:
            if pdate and day0:
                offset = (pdate - day0).days
                if offset < 0:
                    reasons.append(f"promise '{p_raw}' is before the day being imported")
                elif offset > MAX_PROMISE_DAYS:
                    reasons.append(f"promise '{p_raw}' is more than {MAX_PROMISE_DAYS} days after the day being imported")
                promise += max(0, offset) * DAY
            if promise is not None and promise < now_min:
                warn.append("promise is already past")
        if reasons:
            outcomes.append(RowOutcome(k, "quarantined", "; ".join(reasons), ro_id=ro_clean or None))
            continue
        assert dur is not None and promise is not None
        job = cell(row, "job")[:240]
        skill, sw = infer_skill(cell(row, "skill"), job, known)
        if sw:
            warn.append(sw)
        pr_raw = cell(row, "priority")
        pr = parse_priority(pr_raw, prio_yes_no) if pr_raw else None
        if pr_raw and pr is None:
            warn.append(f"priority '{pr_raw}' not understood; drop-off assumed")
        prio, waiter = pr if pr else (1, False)
        line = cell(row, "line")
        key = (ro_clean, _norm(job) or _norm(line), dur)
        if key in seen_lines:
            outcomes.append(RowOutcome(k, "duplicate", f"same job as row {seen_lines[key]}", ro_id=ro_clean))
            continue
        seen_lines[key] = k
        if ro_clean in ro_promise and ro_promise[ro_clean] != promise:
            warn.append(f"other lines of {ro_clean} promise a different time; the earliest is used")
            ro_promise[ro_clean] = min(ro_promise[ro_clean], promise)
        else:
            ro_promise.setdefault(ro_clean, promise)
        vin = re.sub(r"[^A-Za-z0-9]", "", cell(row, "vin")).upper()
        if not vin and ro_clean not in ro_info:
            warn.append("no VIN; the vehicle is identified by its repair order")
        weight = parse_weight(cell(row, "weight"))
        info = ro_info.setdefault(ro_clean, {"vin": vin, "waiter": waiter, "prio": prio, "vehicle": cell(row, "vehicle")[:96], "concern": job})
        info["waiter"] = info["waiter"] or waiter
        info["prio"] = max(info["prio"], prio)
        if vin and not info["vin"]:
            info["vin"] = vin
        n_ops = sum(1 for o in ops if o.ro_id == ro_clean) + 1
        op_id = f"{ro_clean}-{re.sub(r'[^A-Za-z0-9]', '', line)[:12] or n_ops}"
        if any(o.op_id == op_id for o in ops):
            op_id = f"{ro_clean}-{n_ops}"
        try:
            op = Operation(
                op_id=op_id[:64],
                ro_id=ro_clean,
                duration_min=dur,
                required_skill=skill[:64] or "general",
                required_cert=SKILL_CERT.get(skill),
                required_bay_capability=SKILL_BAY.get(skill, "general"),
                vehicle_weight_kg=weight or 1800,
                description=job or None,
            )
        except ValueError as exc:  # a pydantic ValidationError is a ValueError
            outcomes.append(RowOutcome(k, "quarantined", f"invalid values: {str(exc).splitlines()[0]}", ro_id=ro_clean))
            continue
        ops.append(op)
        outcomes.append(
            RowOutcome(k, "accepted", "", warn, ro_clean, {"promise_min": promise, "duration_min": dur, "skill": skill, "waiter": waiter, "priority": prio})
        )

    ros: list[RepairOrder] = []
    for ro_id, info in ro_info.items():
        tok = tokenize_pii(tenant_id, info["vin"] or f"RO:{ro_id}", hmac_key)
        try:
            ros.append(
                RepairOrder(
                    ro_id=ro_id,
                    vehicle_token=tok,
                    promise_min=ro_promise[ro_id],
                    priority=3 if info["waiter"] else max(1, min(2, info["prio"])),
                    lateness_penalty_usd_per_min=1.5 if info["waiter"] else 0.4,
                    gross_contribution_usd=min(50_000.0, round(sum(o.duration_min for o in ops if o.ro_id == ro_id) / 60 * 110.0, 2)),
                    concern=(info["concern"] or None),
                    vehicle_label=info["vehicle"] or None,
                )
            )
        except ValueError as exc:  # never raise on a bad row: set the whole order aside instead
            ops = [o for o in ops if o.ro_id != ro_id]
            for r in outcomes:
                if r.ro_id == ro_id and r.outcome == "accepted":
                    r.outcome, r.reason = "quarantined", f"invalid repair order: {str(exc).splitlines()[0]}"
    return ImportReport(fmt, colmap, outcomes, ros, ops, problems)
