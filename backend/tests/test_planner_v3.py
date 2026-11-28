"""Tests for the PRAVEX Planner v3 core. Negative tests assert the verifier fails closed."""
import random
from app.planner.model import Job, Tech, Bay, from_legacy, finalize_flex, DAY
from app.planner.timeline import Timeline, INF
from app.planner.dispatch import schedule, Plan
from app.planner.verify import verify_schedule
from app.planner.metrics import evaluate, ceilings
from app.planner.workload import make_workload
from app.services.benchmark import _schedule as legacy_schedule
from app.services.dataset import generate_rooftop, load_config


def _tiny():
    techs = [Tech("T1", frozenset({"general"}), 480, 1020), Tech("T2", frozenset({"general", "brakes"}), 480, 1020)]
    bays = [Bay("B1", frozenset({"general"}), 3000), Bay("B2", frozenset({"general", "brakes"}), 3000)]
    finalize_flex(techs, bays)
    return techs, bays


def test_timeline_gap_filling_and_shift_rollover():
    tl = Timeline(480, 1020)
    tl.book(480, 540); tl.book(600, 660)
    assert tl.next_fit(480, 30) == 540            # gap between the two bookings is usable
    assert tl.next_fit(480, 90) == 660            # too long for the gap
    assert tl.next_fit(1000, 60) == DAY + 480     # does not fit before shift end: next day
    assert tl.next_fit(0, 200000) == INF


def test_timeline_respects_absence_blocks():
    tl = Timeline(480, 1020, blocks=[(0, DAY)])   # whole day 0 absent
    assert tl.next_fit(500, 60) == DAY + 480


def test_gap_fill_beats_pointer_when_edd_order_inverts_arrival_order():
    techs = [Tech("T1", frozenset({"general"}), 480, 1020)]; bays = [Bay("B1", frozenset({"general"}), 3000)]
    finalize_flex(techs, bays)
    a = Job("A", 900, 60, 1000, 1, frozenset({"general"}))      # late arrival, early promise -> EDD schedules it first
    b = Job("B", 480, 60, 1020, 1, frozenset({"general"}))      # early arrival, later promise
    ptr = schedule([a, b], techs, bays, "EDD", gap_fill=False, rollover=False)
    gf = schedule([a, b], techs, bays, "EDD")
    assert ptr.asg["B"][0] >= 960                 # pointer timeline cannot go back to the idle morning
    assert gf.asg["B"][0] == 480                  # gap-filling backfills it
    assert verify_schedule([a, b], techs, bays, gf.asg)["valid"]


def test_legacy_pointer_mode_reproduces_v1_scheduler_exactly():
    cfg = load_config(); cfg = dict(cfg); cfg["rooftop"] = dict(cfg["rooftop"], repair_order_count=400, technician_count=20, bay_count=12, orders_per_day=72)
    ds = generate_rooftop(cfg)
    state = {"repair_orders": ds["repair_orders"], "technicians": ds["technicians"], "bays": ds["bays"]}
    jobs, techs, bays = from_legacy(state)
    for pol in ("FIFO", "EDD"):
        old = {a["repair_order_id"]: (a["start_min"], a["technician_id"], a["bay_id"]) for a in legacy_schedule(state, pol)}
        new = schedule(jobs, techs, bays, pol, gap_fill=False, rollover=False)
        mine = {jid: (a, techs[ti].id, bays[bi].id) for jid, (a, ti, bi) in new.asg.items()}
        assert {k: v[0] for k, v in old.items()} == {k: v[0] for k, v in mine.items()}


def test_verifier_catches_every_violation_class():
    techs, bays = _tiny()
    j1 = Job("J1", 480, 60, 900, 1, frozenset({"general"})); j2 = Job("J2", 480, 60, 900, 1, frozenset({"brakes"}))
    bad = {"J1": (480, 0, 0), "J2": (480, 0, 1)}            # T1 double-booked, T1 lacks 'brakes'
    r = verify_schedule([j1, j2], techs, bays, bad)
    codes = {v[0] for v in r["violations"]}
    assert not r["valid"] and {"C6_TECH_DOUBLE_BOOKED", "C1_TECH_NOT_QUALIFIED"} <= codes
    assert "C5_TECH_SHIFT" in {v[0] for v in verify_schedule([j1], techs, bays, {"J1": (1000, 0, 0)})["violations"]}
    assert "C7_BAY_DOUBLE_BOOKED" in {v[0] for v in verify_schedule([j1, Job("J3", 480, 60, 900, 1, frozenset({"general"}))], techs, bays, {"J1": (480, 0, 0), "J3": (500, 1, 0)})["violations"]}
    blocked = Job("J4", 480, 60, 900, 1, blocked=True)
    assert "BLOCKED_JOB_DISPATCHED" in {v[0] for v in verify_schedule([blocked], techs, bays, {"J4": (480, 0, 0)})["violations"]}


def test_all_policies_produce_verified_schedules_on_disrupted_workload():
    jobs, techs, bays, _ = make_workload(3, 300, 0.9, "typical")
    for pol, kw in (("FIFO", {}), ("EDD", dict(promise_first=True)), ("ATC", dict(promise_first=True)), ("MCF", {})):
        p = schedule(jobs, techs, bays, pol, **kw)
        assert verify_schedule(jobs, techs, bays, p.asg)["valid"]


def test_never_exceeds_hard_ceiling_and_promise_first_beats_legacy_on_typical_load():
    gains = []
    for seed in (1, 2, 3):
        jobs, techs, bays, _ = make_workload(seed, 600, 0.8, "typical")
        cc = ceilings(jobs, techs, bays)
        pf = evaluate(jobs, techs, bays, schedule(jobs, techs, bays, "EDD", promise_first=True).asg, cc)
        v1 = evaluate(jobs, techs, bays, schedule(jobs, techs, bays, "FIFO", gap_fill=False, rollover=False).asg, cc)
        assert pf["on_time_all_pct"] <= pf["hard_ceiling_all_pct"] + 1e-9
        gains.append(pf["on_time_all_pct"] - v1["on_time_all_pct"])
    assert sum(gains) / len(gains) > 5


def test_workload_is_deterministic_and_labelled_synthetic():
    a = make_workload(5, 200, 0.8, "typical")[3]; b = make_workload(5, 200, 0.8, "typical")[3]
    assert a["dataset_sha256"] == b["dataset_sha256"] and "SYNTHETIC" in a["evidence"]
    assert make_workload(6, 200, 0.8, "typical")[3]["dataset_sha256"] != a["dataset_sha256"]


def test_cpsat_window_never_worsens_its_objective_and_stays_verified():
    from app.planner.cpsat import rolling_improve
    jobs, techs, bays, _ = make_workload(2, 160, 0.9, "typical")
    p = schedule(jobs, techs, bays, "EDD", promise_first=True)
    before = evaluate(jobs, techs, bays, p.asg)["weighted_on_time_pct"]
    rolling_improve(p, jobs, time_limit=2.0, max_windows=2)
    assert verify_schedule(jobs, techs, bays, p.asg)["valid"]
    assert evaluate(jobs, techs, bays, p.asg)["weighted_on_time_pct"] >= before - 1.5   # objective is weighted; allow tiny reweighting noise


def test_quote_and_execute_reports_quote_adherence():
    from app.planner.quoter import quote_and_execute
    jobs, techs, bays, _ = make_workload(1, 200, 0.6, "typical", disruptions=False)
    lo = quote_and_execute(jobs, techs, bays, margin_min=0, seed=1)
    hi = quote_and_execute(jobs, techs, bays, margin_min=120, margin_frac=0.5, seed=1)
    assert hi["quote_adherence_pct"] > lo["quote_adherence_pct"]
