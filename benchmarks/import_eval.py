"""How well PRAVEX reads dealer exports it has never seen.

Each test file is a synthetic workshop day (the same generator as the benchmarks) written out the way a
different dealer system, or a person, might export it: a different file format, column names, column order,
time, duration and priority conventions, title and totals rows, closed work, blank lines, exact duplicate
lines, and corrupted cells. Every written row carries its expected outcome, so the score is exact:

  files read           the file was understood (header found) and nothing raised
  row recovery         rows that should be accepted, accepted with the right RO, promise and duration
  field accuracy       of those, the right skill (when the file has a skill column) and waiter flag
  quarantine           precision and recall of rows that must be set aside (missing or unreadable values)
  bookkeeping          duplicates, closed work and summary rows put in the right bucket

Two splits use different seeds and different column-name pools: "development" (used while building the
importer) and "holdout" (names and styles held back until the final run). A third set of eight hand-written
files lives in tests/data/dealer_exports with its expected outcomes.

Writes docs/import_results.json. Usage: python benchmarks/import_eval.py [--files 60]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from pravex.adapters.dealer_import import parse_dealer_export  # noqa: E402
from pravex.sim.generator import generate_day  # noqa: E402

DAY0 = date(2026, 12, 4)
HEADERS = {
    "development": {
        "ro_id": ["RO Number", "ro_id", "Repair Order", "RO#", "Job Card No.", "Work Order", "WO Number", "Order No"],
        "job": ["Description", "Job Description", "Operation Description", "Complaint", "Work Description", "Job"],
        "duration": ["Labor Hours", "Sold Hrs", "duration_min", "Minutes", "Book Time", "Est. Labor (hrs)", "Flat Rate", "Duration"],
        "promise": ["Promise Time", "Promised", "Due", "Promised Delivery", "Ready By", "promise_min", "Due By", "ETA"],
        "skill": ["Skill", "Tech Skill", "Skill Code", "Trade", "Category"],
        "priority": ["Waiter", "Customer Waiting", "Priority", "Customer Type", "Waiting"],
        "vin": ["VIN", "Chassis No", "VIN Number"],
        "status": ["Status", "Line Status", "RO Status"],
    },
    "holdout": {
        "ro_id": ["R/O No", "Repair Order #", "RO Nbr", "Ticket", "Jobcard", "WO #", "Order Number", "R.O."],
        "job": ["Labor Description", "Correction", "Service Description", "Task", "Concern", "Op Desc"],
        "duration": ["Est Hrs", "Allowed Time", "Labour Time", "Std Time", "Time Est (min)", "Hours", "Mins", "Estimated Time"],
        "promise": ["Promised Time", "Due Out", "Delivery Time", "Commit Time", "Promise Date", "Ready Time", "Due At", "Promised By"],
        "skill": ["Skill Required", "Specialty", "Required Skill", "Tech Skill"],
        "priority": ["Cust Waiting", "Wait", "Visit Type", "Appointment Type", "Prio"],
        "vin": ["Chassis", "Vehicle ID", "Frame Number"],
        "status": ["Job Status", "Stage", "State"],
    },
}
HEADERS["holdout_2"] = {  # written after the first holdout run, scored once
    "ro_id": ["Ticket ID", "RO Num", "Work Order No", "Repair Order No.", "Order Ref", "R.O. Number"],
    "job": ["Job Notes", "Labor Op Description", "Customer Concern", "Work Performed", "Op Text"],
    "duration": ["Est. Duration", "Labour (min)", "Job Hours", "Sold Hours", "Book Hrs", "Labor Hrs"],
    "promise": ["Promised Pickup", "Promise", "Due Date/Time", "Promised Completion", "Customer Promise", "Pickup Time"],
    "skill": ["Skill Group", "Tech Group", "Skill Code", "Department"],
    "priority": ["Waiter Flag", "Customer Waiting (Y/N)", "Wait/Drop", "Appointment Type"],
    "vin": ["VIN No.", "Vehicle VIN"],
    "status": ["Line Status", "Status Code"],
}
HEADERS["holdout_3"] = {  # written after every importer change, scored once for the final numbers
    "ro_id": ["Repair Order ID", "RO Ref", "Ord#", "Work Ticket", "Docket No", "Job No."],
    "job": ["Service Requested", "Labour Description", "Fault Description", "Repair Description", "Narrative"],
    "duration": ["Standard Hours", "Labour Hours Est", "Est Time (hrs)", "Time Allowed", "Job Time", "Duration (h)"],
    "promise": ["Expected Delivery", "Promised Out", "Delivery Promise", "Committed Time", "Return Time", "Target Completion"],
    "skill": ["Technician Skill", "Work Type", "Skill Set", "Job Category"],
    "priority": ["Customer Waits", "Waiting Customer", "Wait Status", "Service Mode"],
    "vin": ["Vehicle Identification Number", "VIN/Chassis"],
    "status": ["Job State", "Work Status", "Current Status"],
}
HEADERS["holdout_4"] = {  # the final, untouched split: new names and new value conventions (see make_export)
    "ro_id": ["RO No.", "Repair Order Num", "WorkOrder#", "Service Order", "Ref No"],
    "job": ["Operation Text", "Work Requested", "Job Details", "Repair Notes"],
    "duration": ["Hrs Allowed", "Est Hours", "Planned Time", "Labour Hrs (Est)", "Mins Est"],
    "promise": ["Promised Ready", "Customer Promise Time", "Due Back", "Pick-up Promise", "Expected Ready"],
    "skill": ["Skill", "Team", "Tech Category"],
    "priority": ["Waiting?", "Cust. Waiting", "Wait Type"],
    "vin": ["VIN #", "Chassis Number"],
    "status": ["Line State", "Op Status"],
}
HEADERS["holdout_5"] = {  # written after the importer was frozen; the reported generalisation numbers
    "ro_id": ["RO Id", "R.O. No.", "Service Ticket", "Order Code", "Doc No"],
    "job": ["What To Do", "Job Line Text", "Customer Request", "Work Order Text"],
    "duration": ["Estimated Duration", "Allotted Hours", "Labour Mins", "Est. Time", "Book Hours"],
    "promise": ["Promised Delivery Time", "Customer ETA", "Collect By", "Hand Over Time", "Due Time"],
    "skill": ["Discipline", "Skill Needed", "Workshop Section"],
    "priority": ["Waiting In Lounge", "Customer Present", "Waiter/Drop"],
    "vin": ["Chassis/VIN", "VIN Code"],
    "status": ["RO State", "Progress"],
}
EXTRA = ["Advisor", "Mileage In", "Customer Name", "Bay", "Make", "Notes"]
SKILL_SPELLING = {
    "general": ["General", "general", "GEN", "Maintenance", "Mech"],
    "diagnostics": ["Diagnostics", "Diag", "DIAG", "diagnosis"],
    "electrical": ["Electrical", "ELEC", "electric", "Elec"],
    "alignment": ["Alignment", "ALIGN", "align"],
    "ev": ["EV", "ev", "Hybrid/EV", "HV"],
    "transmission": ["Transmission", "TRANS", "Trans", "gearbox"],
}


def _clock(m: int, style: str, rng: random.Random, day_first: bool) -> str:
    d = DAY0 + timedelta(days=m // 1440)
    h, mi = divmod(m % 1440, 60)
    ampm = f"{(h % 12) or 12}:{mi:02d} {'PM' if h >= 12 else 'AM'}"
    dm = f"{d.day:02d}/{d.month:02d}/{d.year}" if day_first else f"{d.month:02d}/{d.day:02d}/{d.year}"
    return {
        "24h": f"{h:02d}:{mi:02d}",
        "ampm": ampm,
        "compact": f"{h:02d}{mi:02d}",
        "iso": f"{d.isoformat()} {h:02d}:{mi:02d}",
        "isoT": f"{d.isoformat()}T{h:02d}:{mi:02d}:00",
        "numeric_date": f"{dm} {h:02d}:{mi:02d}",
        "numeric_date_ampm": f"{dm} {ampm}",
        "month_name": f"{d.day}-{d.strftime('%b')}-{d.year} {h:02d}:{mi:02d}",
        "dotted": f"{d.day:02d}.{d.month:02d}.{d.year} {h:02d}:{mi:02d}",
        "h_sep": f"{h:02d}h{mi:02d}",
        "dot_ampm": f"{(h % 12) or 12}.{mi:02d}{'pm' if h >= 12 else 'am'}",
        "hrs_suffix": f"{h:02d}:{mi:02d} hrs",
        "lower_ampm": f"{(h % 12) or 12}:{mi:02d}{'pm' if h >= 12 else 'am'}",
    }[style]


def _duration(minutes: int, unit: str, comma: bool) -> str:
    if unit == "minutes":
        return str(minutes)
    if unit == "hours":
        v = f"{minutes / 60:.2f}".rstrip("0").rstrip(".")
        return v.replace(".", ",") if comma else v
    if unit == "text_min":
        return f"{minutes} min"
    if unit == "text_h":
        return f"{minutes / 60:g}h".replace(".", ",") if comma else f"{minutes / 60:g}h"
    if unit == "hm_short":
        h, mi = divmod(minutes, 60)
        return f"{h}h {mi}m" if h else f"{mi}m"
    if unit == "word_hours":
        return f"{minutes / 60:g} hours"
    if unit == "text_hm":
        h, mi = divmod(minutes, 60)
        return f"{h} hr {mi} min" if h else f"{mi} min"
    h, mi = divmod(minutes, 60)
    return f"{h}:{mi:02d}"


def make_export(seed: int, split: str) -> tuple[bytes, str, dict[int, list[Any]], dict[str, Any]]:
    rng = random.Random(seed)
    snap = generate_day(seed, rng.choice(["small", "metro", "high_volume"]))
    pool = HEADERS[split]
    fmt = rng.choice(["csv", "semicolon", "tsv16", "pipe", "json", "xlsx"])
    native = rng.random() < 0.1
    style = {
        "fmt": fmt,
        "time": "minutes" if native else rng.choice(["24h", "ampm", "compact", "iso", "isoT", "numeric_date", "numeric_date_ampm", "month_name", "dotted"]),
        "day_first": rng.random() < 0.5,
        "dur": "minutes" if native else rng.choice(["minutes", "hours", "text_min", "text_h", "clock"]),
        "skill_col": rng.random() < 0.7,
        "prio_col": rng.random() < 0.85,
        "vin_col": rng.random() < 0.6,
        "status_col": rng.random() < 0.5,
        "title_rows": 0 if fmt == "json" else rng.choice([0, 0, 1, 2]),
        "totals_row": fmt != "json" and rng.random() < 0.4,
    }
    style["prio_words"] = rng.choice([("Waiter", "Drop-off"), ("Y", "N"), ("Yes", "No"), ("W", "D"), ("Waiting", "Drop off")])  # one convention per file
    if split == "holdout_5":
        style["time"] = rng.choice([style["time"], "hrs_suffix", "lower_ampm"])
        style["dur"] = rng.choice([style["dur"], "hm_short", "word_hours"])
    if split == "holdout_4":
        style["time"] = rng.choice([style["time"], "h_sep", "dot_ampm"])
        style["dur"] = rng.choice([style["dur"], "text_hm"])
        style["prio_words"] = rng.choice([style["prio_words"], ("Customer waiting", "Not waiting")])
    if style["time"] == "numeric_date" and fmt == "semicolon":
        style["time"] = "dotted"
    cols = ["ro_id", "job", "duration", "promise"] + [
        c for c, on in (("skill", style["skill_col"]), ("priority", style["prio_col"]), ("vin", style["vin_col"]), ("status", style["status_col"])) if on
    ]
    if native:
        names = {
            "ro_id": "ro_id",
            "job": "description",
            "duration": "duration_min",
            "promise": "promise_min",
            "skill": "skill",
            "priority": "priority",
            "vin": "vin",
            "status": "status",
        }
    else:
        names = {c: rng.choice([n for n in pool[c] if not n.endswith("_min")]) for c in cols}  # "_min" names mean PRAVEX's minutes
        if style["dur"] == "hours" and not any(w in names["duration"].lower() for w in ("hour", "hr", "flat", "sold")):
            names["duration"] = rng.choice([n for n in pool["duration"] if any(w in n.lower() for w in ("hour", "hr", "flat"))] or ["Hours"])
        if style["dur"] == "hours" and "min" in names["duration"].lower():
            names["duration"] = "Hours"
        if style["dur"] == "minutes" and any(w in names["duration"].lower() for w in ("hour", "hr", "flat", "sold", "(h)")):
            names["duration"] = rng.choice(["Minutes", "Time Est (min)", "Mins", "duration_min"])
    extras = rng.sample(EXTRA, rng.randint(0, 2))
    order = cols + extras
    rng.shuffle(order)
    comma = fmt == "semicolon"
    ro_by = {r.ro_id: r for r in snap.repair_orders}
    rows: list[tuple[list[str], list[Any]]] = []
    vins: dict[str, str] = {}
    seen_jobs: set[tuple[str, str, int]] = set()
    for op in snap.operations:
        ro = ro_by[op.ro_id]
        waiter = ro.priority >= 3
        promise_txt = str(ro.promise_min) if native else _clock(ro.promise_min, style["time"], rng, style["day_first"])
        vals = {
            "ro_id": ro.ro_id,
            "job": op.description or "Service",
            "duration": _duration(op.duration_min, style["dur"], comma),
            "promise": promise_txt,
            "skill": rng.choice(SKILL_SPELLING.get(op.required_skill, [op.required_skill])),
            "priority": str(ro.priority) if native else style["prio_words"][0 if waiter else 1],
            "vin": vins.setdefault(ro.ro_id, "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ0123456789") for _ in range(17))),
            "status": "Open",
            "Advisor": rng.choice(["Ravi", "Anil", "Maria", "Tom"]),
            "Mileage In": str(rng.randint(5000, 150000)),
            "Customer Name": "Customer",
            "Bay": "",
            "Make": "Supra",
            "Notes": "",
        }
        exp = ["accepted", ro.ro_id, ro.promise_min, op.duration_min, op.required_skill if style["skill_col"] else None, waiter if style["prio_col"] else False]
        job_key = (ro.ro_id, op.description or "", op.duration_min)
        if job_key in seen_jobs:
            exp = ["ambiguous"]  # the same job twice on one order with no line number: a repeat or a double export
        seen_jobs.add(job_key)
        r = rng.random()
        if r < 0.04:
            vals["promise"], exp = rng.choice(["", "TBD", "call customer", "n/a"]), ["quarantined"]
        elif r < 0.08:
            vals["duration"], exp = rng.choice(["", "N/A", "-30", "abc", "?"]), ["quarantined"]
        elif r < 0.10:
            vals["ro_id"], exp = "", ["quarantined"]
        elif r < 0.13 and style["status_col"]:
            vals["status"], exp = rng.choice(["Closed", "Invoiced", "Completed"]), ["skipped"]
        rows.append(([vals[c] for c in order], exp))
        if exp[0] == "accepted" and rng.random() < 0.04:
            rows.append(([vals[c] for c in order], ["duplicate"]))
        if rng.random() < 0.02:
            rows.append((["" for _ in order], ["skipped"]))
    header = [names.get(c, c) for c in order]
    title = [["Open repair orders", f"printed {DAY0.isoformat()}"], [""]][: style["title_rows"]]
    grid: list[list[str]] = [*title, header] + [r for r, _ in rows]
    expected = {len(title) + 2 + i: e for i, (_, e) in enumerate(rows)}
    if style["totals_row"]:
        grid.append(["Total"] + [""] * (len(order) - 1))
        expected[len(grid)] = ["skipped"]
    if fmt == "json":
        recs = [dict(zip(header, r, strict=True)) for r, _ in rows]
        data = json.dumps({"repairOrders": recs}).encode()
        name = "export.json"
    elif fmt == "xlsx":
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        dur_j = order.index("duration")
        for i, row in enumerate(grid):
            is_data = len(title) < i < len(title) + 1 + len(rows)
            out: list[Any] = list(row)
            if is_data and style["dur"] in ("minutes", "hours"):
                try:
                    out[dur_j] = float(str(row[dur_j]).replace(",", "."))  # a real number cell, as Excel stores it
                except ValueError:
                    pass
            ws.append(out)
        buf = io.BytesIO()
        wb.save(buf)
        data, name = buf.getvalue(), "export.xlsx"
    else:
        delim = {"csv": ",", "semicolon": ";", "tsv16": "\t", "pipe": "|"}[fmt]
        sio = io.StringIO()
        csv.writer(sio, delimiter=delim, lineterminator="\r\n").writerows(grid)
        text = sio.getvalue()
        data = text.encode("utf-16") if fmt == "tsv16" else text.encode("utf-8")
        name = "export.txt" if fmt in ("tsv16", "pipe") else "export.csv"
    return data, name, expected, style


def score(report: Any, expected: dict[int, list[Any]]) -> dict[str, int]:
    got = {r.row: r for r in report.rows}
    c = dict.fromkeys(
        [
            "should_accept",
            "recovered",
            "skill_n",
            "skill_ok",
            "waiter_n",
            "waiter_ok",
            "should_quarantine",
            "quarantine_hit",
            "quarantined",
            "book_n",
            "book_ok",
            "rows",
            "rows_ok",
        ],
        0,
    )
    for row, exp in expected.items():
        if exp[0] == "ambiguous":
            continue
        r = got.get(row)
        c["rows"] += 1
        ok = r is not None and r.outcome == exp[0]
        if exp[0] == "accepted":
            c["should_accept"] += 1
            if ok and r is not None and r.ro_id == exp[1] and r.fields.get("promise_min") == exp[2] and r.fields.get("duration_min") == exp[3]:
                c["recovered"] += 1
                if exp[4] is not None:
                    c["skill_n"] += 1
                    c["skill_ok"] += int(r.fields.get("skill") == exp[4])
                if exp[5] is not None:
                    c["waiter_n"] += 1
                    c["waiter_ok"] += int(bool(r.fields.get("waiter")) == bool(exp[5]))
            else:
                ok = False
        elif exp[0] == "quarantined":
            c["should_quarantine"] += 1
            c["quarantine_hit"] += int(ok)
        else:
            c["book_n"] += 1
            c["book_ok"] += int(ok)
        c["rows_ok"] += int(ok)
    c["quarantined"] = sum(1 for row, r in got.items() if r.outcome == "quarantined" and row in expected and expected[row][0] != "ambiguous")
    return c


def _pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


def summarise(totals: dict[str, int], files: int, files_ok: int) -> dict[str, Any]:
    t = totals
    return {
        "files": files,
        "files_read_pct": _pct(files_ok, files),
        "rows": t["rows"],
        "row_outcome_accuracy_pct": _pct(t["rows_ok"], t["rows"]),
        "row_recovery_pct": _pct(t["recovered"], t["should_accept"]),
        "skill_accuracy_pct": _pct(t["skill_ok"], t["skill_n"]),
        "waiter_accuracy_pct": _pct(t["waiter_ok"], t["waiter_n"]),
        "quarantine_recall_pct": _pct(t["quarantine_hit"], t["should_quarantine"]),
        "quarantine_precision_pct": _pct(t["quarantine_hit"], t["quarantined"]),
        "bookkeeping_pct": _pct(t["book_ok"], t["book_n"]),
    }


def run_generated(split: str, seeds: range) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    totals: dict[str, int] = {}
    ok_files, misses = 0, []
    for seed in seeds:
        data, name, expected, style = make_export(seed, split)
        try:
            rep = parse_dealer_export(data, name, tenant_id="t", hmac_key="k", now_min=480)
        except Exception as exc:  # noqa: BLE001 - a crash is the thing being measured
            misses.append({"seed": seed, "style": style, "crash": repr(exc)})
            totals["rows"] = totals.get("rows", 0) + len(expected)
            continue
        if rep.columns:
            ok_files += 1
        c = score(rep, expected)
        for k, v in c.items():
            totals[k] = totals.get(k, 0) + v
        if c["rows_ok"] < c["rows"]:
            bad = [
                (row, exp, (rep_row.outcome, rep_row.reason, rep_row.fields) if rep_row else None)
                for row, exp in expected.items()
                for rep_row in [next((x for x in rep.rows if x.row == row), None)]
                if not (
                    rep_row
                    and rep_row.outcome == exp[0]
                    and (exp[0] != "accepted" or (rep_row.fields.get("promise_min") == exp[2] and rep_row.fields.get("duration_min") == exp[3]))
                )
            ][:3]
            misses.append({"seed": seed, "style": style, "problems": rep.problems, "columns": rep.columns, "examples": bad})
    for k in (
        "should_accept",
        "recovered",
        "skill_n",
        "skill_ok",
        "waiter_n",
        "waiter_ok",
        "should_quarantine",
        "quarantine_hit",
        "quarantined",
        "book_n",
        "book_ok",
        "rows",
        "rows_ok",
    ):
        totals.setdefault(k, 0)
    return summarise(totals, len(seeds), ok_files), misses


def run_hand_written(folder_name: str = "dealer_exports") -> tuple[dict[str, Any], dict[str, Any]]:
    folder = ROOT / "tests" / "data" / folder_name
    expected_all = json.loads((folder / "expected.json").read_text())
    totals: dict[str, int] = {}
    per_file, ok_files = {}, 0
    for fname, exp in expected_all.items():
        expected = {int(k): v for k, v in exp.items()}
        rep = parse_dealer_export((folder / fname).read_bytes(), fname, tenant_id="t", hmac_key="k", now_min=480)
        ok_files += int(bool(rep.columns))
        c = score(rep, expected)
        per_file[fname] = {"rows_ok": c["rows_ok"], "rows": c["rows"], "format": rep.file_format, "problems": rep.problems}
        for k, v in c.items():
            totals[k] = totals.get(k, 0) + v
    return summarise(totals, len(expected_all), ok_files), per_file


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=60)
    ap.add_argument(
        "--split",
        choices=["development", "holdout", "holdout_2", "holdout_3", "holdout_4", "holdout_5", "hand", "hand_2", "hand_3", "hand_4", "hand_5", "all"],
        default="all",
    )
    ap.add_argument("--show", type=int, default=0, help="print this many failing files")
    ap.add_argument("--out", default=str(ROOT / "docs" / "import_results.json"))
    a = ap.parse_args()
    out: dict[str, Any] = {"generated_at": datetime.now().isoformat(timespec="seconds")}
    if a.split in ("development", "all"):
        out["development"], miss = run_generated("development", range(0, a.files))
        print("development", json.dumps(out["development"]))
        for m in miss[: a.show]:
            print(json.dumps(m, default=str)[:900])
    if a.split in ("holdout", "all"):
        out["holdout"], miss = run_generated("holdout", range(10_000, 10_000 + a.files))
        print("holdout", json.dumps(out["holdout"]))
        for m in miss[: a.show]:
            print(json.dumps(m, default=str)[:900])
    if a.split in ("holdout_2", "all"):
        out["holdout_2"], miss = run_generated("holdout_2", range(20_000, 20_000 + a.files))
        print("holdout_2", json.dumps(out["holdout_2"]))
        for m in miss[: a.show]:
            print(json.dumps(m, default=str)[:900])
    if a.split in ("holdout_3", "all"):
        out["holdout_3"], miss = run_generated("holdout_3", range(30_000, 30_000 + a.files))
        print("holdout_3", json.dumps(out["holdout_3"]))
        for m in miss[: a.show]:
            print(json.dumps(m, default=str)[:900])
    if a.split in ("holdout_4", "all"):
        out["holdout_4"], miss = run_generated("holdout_4", range(40_000, 40_000 + a.files))
        print("holdout_4", json.dumps(out["holdout_4"]))
        for m in miss[: a.show]:
            print(json.dumps(m, default=str)[:900])
    if a.split in ("holdout_5", "all"):
        out["holdout_5"], miss = run_generated("holdout_5", range(50_000, 50_000 + a.files))
        print("holdout_5", json.dumps(out["holdout_5"]))
        for m in miss[: a.show]:
            print(json.dumps(m, default=str)[:900])
    if a.split in ("hand", "all"):
        out["hand_written"], out["hand_written_files"] = run_hand_written()
        print("hand-written", json.dumps(out["hand_written"]))
    if a.split in ("hand_2", "all"):
        out["hand_written_2"], out["hand_written_2_files"] = run_hand_written("dealer_exports_set2")
        print("hand-written 2", json.dumps(out["hand_written_2"]))
    if a.split in ("hand_3", "all"):
        out["hand_written_3"], out["hand_written_3_files"] = run_hand_written("dealer_exports_set3")
        print("hand-written 3", json.dumps(out["hand_written_3"]))
    if a.split in ("hand_4", "all"):
        out["hand_written_4"], out["hand_written_4_files"] = run_hand_written("dealer_exports_set4")
        print("hand-written 4", json.dumps(out["hand_written_4"]))
    if a.split in ("hand_5", "all"):
        out["hand_written_5"], out["hand_written_5_files"] = run_hand_written("dealer_exports_set5")
        print("hand-written 5", json.dumps(out["hand_written_5"]))
    if a.split == "all":
        Path(a.out).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
