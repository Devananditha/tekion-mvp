"""The repair-order importer on messy dealer exports: it reads what it can and sets the rest aside, never raising."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pravex.adapters.dealer_import import (
    duration_unit_is_hours,
    parse_clock,
    parse_dealer_export,
    parse_duration,
    parse_priority,
    read_grid,
)

DATA = Path(__file__).resolve().parents[1] / "data"
SETS = ["dealer_exports", "dealer_exports_set2", "dealer_exports_set3", "dealer_exports_set4", "dealer_exports_set5"]


def _imp(data: bytes, name: str = "x.csv", **kw: object):  # type: ignore[no-untyped-def]
    return parse_dealer_export(data, name, tenant_id="t-1", hmac_key="test-key", **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize("folder", SETS)
def test_hand_written_exports_match_their_expected_rows(folder: str) -> None:
    root = DATA / folder
    expected = json.loads((root / "expected.json").read_text())
    for name, rows in expected.items():
        rep = _imp((root / name).read_bytes(), name)
        got = {r.row: r for r in rep.rows}
        for k, exp in rows.items():
            r = got.get(int(k))
            assert r is not None, (name, k)
            assert r.outcome == exp[0], (name, k, r.reason)
            if exp[0] == "accepted":
                assert r.ro_id == exp[1], (name, k)
                assert r.fields["promise_min"] == exp[2], (name, k)
                assert r.fields["duration_min"] == exp[3], (name, k)
                if exp[5] is not None:
                    assert r.fields["waiter"] is exp[5], (name, k)


@pytest.mark.parametrize(
    "blob",
    [b"", b"\x00\x01\x02garbage", b"just one line of text", b"a,b,c\n", b"RO,Promise\n1,\n", b'{"not": "a list"}', b"\xff\xfe\x00"],
)
def test_garbage_never_raises_and_loads_nothing(blob: bytes) -> None:
    rep = _imp(blob, "upload.csv")
    assert rep.repair_orders == [] or all(r.ro_id for r in rep.repair_orders)
    assert rep.problems or not rep.operations


def test_bad_rows_are_quarantined_with_reasons_and_the_rest_loads() -> None:
    text = (
        "RO,Job,Hours,Promised\n"
        "A-1,Brake pads,1.5,17:00\n"
        ",Oil change,0.5,12:00\n"
        "A-2,Battery,-1,13:00\n"
        "A-3,Alignment,1,not a time\n"
        "A-4,Wipers,0.2,25/25/2026\n"
        "TOTAL,,3.2,\n"
    )
    rep = _imp(text.encode(), existing_ro_ids={"A-9"})
    counts = rep.counts()
    assert counts["accepted"] == 1 and [r.ro_id for r in rep.repair_orders] == ["A-1"]
    reasons = " | ".join(r.reason for r in rep.rows if r.outcome == "quarantined")
    assert "repair order" in reasons and "duration" in reasons and "promise" in reasons
    assert counts["skipped"] >= 1  # the totals row


def test_an_order_already_open_is_not_loaded_twice() -> None:
    rep = _imp(b"RO,Job,Mins,Due\nB-1,Service,60,16:00\n", existing_ro_ids={"B-1"})
    assert not rep.repair_orders and rep.rows[0].outcome == "quarantined"


def test_duplicate_lines_are_flagged_not_doubled() -> None:
    rep = _imp(b"RO,Job,Mins,Due\nC-1,Service,60,16:00\nC-1,Service,60,16:00\n")
    assert rep.counts()["duplicate"] == 1 and len(rep.operations) == 1


def test_lines_of_one_order_take_the_earliest_promise() -> None:
    rep = _imp(b"RO,Job,Mins,Due\nD-1,Brakes,60,16:00\nD-1,Oil,30,14:00\n")
    assert rep.repair_orders[0].promise_min == 14 * 60
    assert any("earliest" in w for r in rep.rows for w in r.warnings)


def test_vin_is_tokenised_never_stored() -> None:
    vin = "1HGCM82633A004352"
    rep = _imp(f"RO,VIN,Job,Mins,Due\nE-1,{vin},Service,60,16:00\n".encode())
    tok = rep.repair_orders[0].vehicle_token
    assert tok.startswith("tok_") and vin not in tok


def test_ev_jobs_need_the_high_voltage_certificate() -> None:
    rep = _imp(b"RO,Job,Skill,Mins,Due\nF-1,Battery pack check,EV,90,16:00\n")
    op = rep.operations[0]
    assert op.required_skill == "ev" and op.required_cert == "ev_hv" and op.required_bay_capability == "ev"


@pytest.mark.parametrize(
    ("raw", "hours", "minutes"),
    [("90", False, 90), ("1.5", True, 90), ("1:30", False, 90), ("1h30", False, 90), ("1 hr 30 min", False, 90), ("45 min", True, 45), ("2,5", True, 150)],
)
def test_durations(raw: str, hours: bool, minutes: int) -> None:
    assert parse_duration(raw, hours) == minutes


def test_duration_unit_from_header_or_values() -> None:
    assert duration_unit_is_hours("Std Hrs", ["1", "2"]) is True
    assert duration_unit_is_hours("Labour", ["60", "90", "120"]) is False
    assert duration_unit_is_hours("Time", ["0.5", "1.5", "2"]) is True


@pytest.mark.parametrize(
    ("raw", "minutes"),
    [("17:00", 1020), ("5pm", 1020), ("5:30 PM", 1050), ("1700", 1020), ("17h00", 1020), ("noon", 720), ("EOD", 1080), ("2026-12-04T09:15:00Z", 555)],
)
def test_clock_times(raw: str, minutes: int) -> None:
    assert parse_clock(raw, 1080)[0] == minutes


def test_priority_words_and_numbers() -> None:
    assert parse_priority("Waiting", True) == (3, True)
    assert parse_priority("drop off", True)[1] is False
    assert parse_priority("1", False)[1] is False


def test_formats_are_detected() -> None:
    assert read_grid(b"a;b\n1;2\n", "x.csv")[0] == "csv (semicolon)"
    assert read_grid("a\tb\n1\t2\n".encode("utf-16"), "x.txt")[1][1] == ["1", "2"]
    assert read_grid(b'[{"a": 1}]', "x.json")[1][0] == ["a"]


def test_oversized_and_too_many_rows_are_refused_without_raising() -> None:
    big = b"RO,Job,Mins,Due\n" + b"".join(f"G-{i},Service,60,16:00\n".encode() for i in range(6000))
    rep = _imp(big)
    assert rep.problems and len(rep.operations) <= 5000


def test_a_customer_name_column_is_never_stored_as_the_job() -> None:
    rep = _imp(b"RO,Customer Name,Mins,Due\nH-1,Priya Raman,60,16:00\n")
    assert rep.operations and all("Priya" not in (o.description or "") for o in rep.operations)
    assert all("Priya" not in (r.concern or "") for r in rep.repair_orders)
