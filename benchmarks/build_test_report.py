"""Build docs/TEST_REPORT.md from the result files every test and benchmark writes. No number is typed by hand.

python benchmarks/build_test_report.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "docs"


def load(name: str) -> dict:
    p = D / name
    return json.loads(p.read_text()) if p.exists() else {}


def row(area: str, metric: str, result: str, target: str, ok: bool | None, note: str = "") -> str:
    status = "n/a" if ok is None else ("**PASS**" if ok else "**FAIL**")
    return f"| {area} | {metric} | {result} | {target} | {status} | {note} |"


def pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1f}%"


def main() -> None:
    camp, scale, pub, quote, load_r = (
        load("test_campaign.json"),
        load("scale_results.json"),
        load("public_data_results.json"),
        load("promise_quote_results.json"),
        load("load_results.json"),
    )
    net, tk, bizr = load("promise_network_results.json"), load("tekion_scale_results.json"), load("business_results.json")
    rows: list[str] = []
    fails: list[str] = []

    def add(area: str, metric: str, result: str, target: str, ok: bool | None, note: str = "") -> None:
        rows.append(row(area, metric, result, target, ok, note))
        if ok is False:
            fails.append(f"{area}: {metric} ({result} vs {target})")

    # ---------------------------------------------------------------- tests
    suite_lines = []
    for db, res in camp.items():
        tot = sum(r["tests"] - r["skipped"] for r in res.values())
        ok = sum(r["passed"] for r in res.values())
        add("Tests", f"Automated tests passing ({db})", f"{ok}/{tot} ({100 * ok / max(1, tot):.1f}%)", "100%", ok == tot and tot > 0)
        for name, r in res.items():
            suite_lines.append(f"| {db} | {name} | {r['passed']} | {r['failed']} | {r['skipped']} | {r['wall_s']} s |")

    # ---------------------------------------------------------------- correctness / accuracy (JSPLIB)
    js = {**pub.get("jsplib", {}).get("summary", {}), **pub.get("jsplib_slack", {}).get("summary", {})}
    for key, label, target, gated in [
        ("promise=1.1xopt,budget=4.4s", "JSPLIB: every promise kept, promise = proven optimum + 10%, 4.4 s", ">= 90%", True),
        ("promise=1.05xopt,budget=4.4s", "JSPLIB: every promise kept, promise = proven optimum + 5%, 4.4 s", ">= 90%", True),
        ("promise=1.0xopt,budget=30.0s", "JSPLIB: proven-optimal schedule found, 30 s (stretch)", ">= 90%", True),
        ("promise=1.0xopt,budget=4.4s", "JSPLIB: proven-optimal schedule found, 4.4 s (stretch)", "reported", False),
    ]:
        s = js.get(key)
        if s:
            v = s["zero_broken_pct"]
            add("Accuracy", label, f"{v}% of {s['instances']}", target, (v >= 90) if gated else None, f"feasible {s['feasible_pct']}%")
    # ---------------------------------------------------------------- real data
    vw = pub.get("vw", {}).get("summary")
    if vw:
        add(
            "Real data (VW)",
            "Days PRAVEX breaks no more promises than the advisor rule",
            pct(vw["no_more_broken_than_advisor_pct"]),
            ">= 90%",
            vw["no_more_broken_than_advisor_pct"] >= 90,
        )
        add(
            "Real data (VW)",
            "Broken promises a day, advisor -> PRAVEX",
            f"{vw['broken_per_day_advisor']} -> {vw['broken_per_day_pravex']} ({vw['breaks_prevented_pct']}% prevented"
            + (f", 95% CI {vw['breaks_prevented_ci95'][0]}-{vw['breaks_prevented_ci95'][1]})" if vw.get("breaks_prevented_ci95") else ")"),
            "fewer",
            vw["broken_per_day_pravex"] < vw["broken_per_day_advisor"],
        )
        add(
            "Real data (VW)",
            "Plans verified (C1-C7) / feasible (independent oracle)",
            f"{vw['verified_pct']}% / {vw['oracle_ok_pct']}%",
            "100%",
            vw["verified_pct"] == 100 and vw["oracle_ok_pct"] == 100,
        )
        add("Real data (VW)", "Planner time p95", f"{vw['time_p95_s']} s", "<= 4.5 s", vw["time_p95_s"] <= 4.5)
        add(
            "Real data (VW)",
            "Bay-hours recovered a day / modelled cost",
            f"{vw['bay_hours_recovered_per_day']} h / -{vw['cost_reduction_pct']}%",
            "reported",
            None,
        )
    hr = pub.get("vw_headroom")
    if hr:
        add(
            "Real data (VW)",
            "Promise savings captured vs a 30 s search (busiest days)",
            f"{hr['captured_pct']}%",
            ">= 90%",
            hr["captured_pct"] >= 90,
            f"{hr['proven_optimal_days']} day(s) proven optimal",
        )
    q = quote.get("summary")
    if q:
        lf = q["like_for_like_both_same_day"]
        add(
            "Promise Quote (VW)",
            "Promises kept when quoted at 90%",
            f"{lf['kept_quote90_pct']}%"
            + (f" (CI {lf['kept_quote90_ci95'][0]}-{lf['kept_quote90_ci95'][1]})" if lf.get("kept_quote90_ci95") else "")
            + f" (habit {lf['kept_habit_pct']}%)",
            ">= 90%",
            lf["kept_quote90_pct"] >= 90,
            f"{lf['vehicles']} vehicles, {q['days']} days",
        )
        add(
            "Promise Quote (VW)",
            "Median promise time vs habit",
            f"{lf['quote90_minus_habit_minutes_median']} min",
            "<= 0 (no later)",
            lf["quote90_minus_habit_minutes_median"] <= 0,
        )
    ns = net.get("summary")
    if ns:
        add(
            "Promise Network (VW)",
            "Vehicles served today, single stores -> dealer group",
            f"{ns['served_today_solo_pct']}% -> {ns['served_today_network_pct']}% ({ns['transferred']} moved)",
            "more",
            ns["served_today_network_pct"] > ns["served_today_solo_pct"],
            f"{ns['groups']} groups, {ns['vehicles']:,} vehicles",
        )
        add(
            "Promise Network (VW)",
            "Promises kept for vehicles moved to a sister store",
            f"{ns['transferred_kept_pct']}%",
            ">= 90%",
            (ns["transferred_kept_pct"] or 0) >= 90,
        )
        add(
            "Promise Network (VW)",
            "Home stores' own promises kept (no harm)",
            f"{ns['home_promises_kept_solo_pct']}% -> {ns['home_promises_kept_with_network_pct']}%",
            "no drop > 0.5 pt",
            ns["home_promises_kept_with_network_pct"] >= ns["home_promises_kept_solo_pct"] - 0.5,
        )
    biz = pub.get("vw", {}).get("business_at_this_dealer")
    if biz:
        add(
            "Business (VW)",
            "Dealer return on PRAVEX fees at the dealer's real volume (India price book, recovery only)",
            f"{biz['dealer_roi_multiple']}x (net INR {biz['dealer_net_gain_inr'] / 1e5:.1f} lakh/yr)",
            "> 1x",
            biz["dealer_roi_multiple"] > 1,
            "deck unit values",
        )
        add("Business (VW)", "PRAVEX gross margin on this rooftop", f"{biz['pravex_gross_margin_pct']}%", ">= 70%", biz["pravex_gross_margin_pct"] >= 70)

    for region, cur, unit in (("india", "INR", 1e5), ("north_america", "USD", 1e3)):
        rb = bizr.get(region, {})
        for case in ("deck", "conservative", "promises_only", "loss"):
            r = rb.get("typical_rooftop", {}).get(case)
            if r:
                amt = f"INR {r['dealer_net'] / unit:.1f} lakh" if cur == "INR" else f"${r['dealer_net'] / unit:,.0f}k"
                add(
                    f"Business ({region.replace('_', ' ').title()}, typical rooftop)",
                    f"Dealer net and return, {case.replace('_', ' ')} case",
                    f"{amt}/yr, {r['dealer_roi_multiple']}x; PRAVEX keeps {r['pravex_value_capture_pct']}%",
                    "dealer > 1x, PRAVEX margin >= 70%",
                    r["dealer_roi_multiple"] > 1 and r["pravex_gross_margin_pct"] >= 70,
                    f"PRAVEX margin {r['pravex_gross_margin_pct']}%, CAC payback {r['cac_payback_months']} mo",
                )
        mc = rb.get("monte_carlo_typical")
        if mc:
            lo = mc["dealer_net_p5_median_p95"][0]
            add(
                f"Business ({region.replace('_', ' ').title()}, typical rooftop)",
                f"Monte Carlo, {mc['draws']:,} draws, all assumptions varied at once (see BUSINESS_MODEL.md)",
                f"dealer gains {100 * mc['p_dealer_gains']:.0f}%, PRAVEX profitable {100 * mc['p_pravex_profitable']:.0f}% of draws",
                ">= 95% both",
                mc["p_dealer_gains"] >= 0.95 and mc["p_pravex_profitable"] >= 0.95,
                f"dealer net p5 {('INR %.1f lakh' % (lo / 1e5)) if cur == 'INR' else ('$%.0fk' % (lo / 1e3))}",
            )
        tor = rb.get("tornado_typical_conservative", [])
        if len(tor) > 2:
            add(
                f"Business ({region.replace('_', ' ').title()}, typical rooftop)",
                "Tornado: assumptions that move dealer net most (+-50%)",
                ", ".join(t["assumption"].replace("_", " ") for t in tor[1:4]),
                "reported",
                None,
                "a pilot should measure these first",
            )
        ts = rb.get("tekion_scale", {})
        if ts.get("conservative"):
            f = (lambda v: f"INR {v / 1e7:,.0f} crore") if cur == "INR" else (lambda v: f"${v / 1e6:,.0f}M")
            add(
                "Business (Tekion scale)",
                f"PRAVEX ARR at 3,000 typical rooftops, {region.replace('_', ' ')} (conservative / loss)",
                f"{f(ts['conservative']['pravex_arr'])} / {f(ts['loss']['pravex_arr'])}",
                "reported",
                None,
            )

    # ---------------------------------------------------------------- scale and performance
    curve = scale.get("curve", [])
    if curve:
        by: dict[str, list[dict]] = {}
        for r in curve:
            by.setdefault(r["archetype"], []).append(r)
        for arch, rs in by.items():
            jobs = max(r["jobs"] for r in rs)
            plan = max(r["plan_s"] for r in rs)
            path = max(r["path_s"] for r in rs)
            target_path = 5.0 if jobs <= 1100 else 7.0
            add(
                "Scale",
                f"{arch} (~{jobs} jobs): plan / end-to-end, worst of {len(rs)}",
                f"{plan:.2f} s / {path:.2f} s",
                f"<= 4.5 s / <= {target_path:.0f} s",
                plan <= 4.5 and path <= target_path,
                f"broken {sum(r['broken_advisor'] for r in rs)} -> {sum(r['broken_pravex'] for r in rs)}; verified {all(r['verified'] for r in rs)}",
            )
    fl = scale.get("fleet")
    if fl:
        add(
            "Scale",
            f"Fleet: {fl['rooftops']} rooftops, {fl['jobs']:,} jobs",
            f"{fl['rooftop_recoveries_per_hour']} recoveries/h on {fl['cpu_cores']} cores; p95 {fl['latency_p95_s']} s",
            "all verified",
            fl["verified_pct"] == 100 and fl["oracle_ok_pct"] == 100,
            f"no more broken than advisor {fl['no_more_broken_than_advisor_pct']}%; {fl['breaks_prevented_pct']}% prevented",
        )
    sd = tk.get("seed")
    if sd:
        add(
            "Tekion scale",
            "Busy day for 3,000 real-shaped rooftops in PostgreSQL",
            f"{sd['jobs']:,} jobs, {sd['ros']:,} ROs seeded in {sd['seconds']} s; database {sd['database']['size_mb']} MB",
            "loads",
            sd["rooftops"] == 3000,
        )
    pr = tk.get("probe", {})
    if "small_db" in pr and "large_db" in pr:
        worst = 0.0
        for k, a in pr["small_db"]["routes"].items():
            b = pr["large_db"]["routes"].get(k)
            if b and k != "/api/v1/recovery/run":
                worst = max(worst, b["p50_ms"] / max(1.0, a["p50_ms"]))
        add(
            "Tekion scale",
            f"Screen and quote latency p50, {pr['small_db']['database']['jobs']:,} -> {pr['large_db']['database']['jobs']:,} jobs in the database",
            f"worst route x{worst:.2f}",
            "<= 1.5x (flat)",
            worst <= 1.5,
        )
        rec_s, rec_l = pr["small_db"]["routes"]["/api/v1/recovery/run"], pr["large_db"]["routes"]["/api/v1/recovery/run"]
        add(
            "Tekion scale",
            "Recovery p95, small -> 3,000-rooftop database",
            f"{rec_s['p95_ms'] / 1000:.2f} -> {rec_l['p95_ms'] / 1000:.2f} s",
            "<= 5.5 s",
            rec_l["p95_ms"] <= 5500,
            f"5xx: {pr['large_db']['errors_5xx']}",
        )
    if "large_db_cold" in pr:
        c = pr["large_db_cold"]["routes"]
        add(
            "Tekion scale",
            "Cold rooftops from the 3,000: overview / network quote / recovery p95",
            f"{c['/api/v1/workshop/overview']['p95_ms']} ms / {c['/api/v1/network/quote']['p95_ms']} ms / {c['/api/v1/recovery/run']['p95_ms'] / 1000:.2f} s",
            "reads <= 1 s",
            c["/api/v1/network/quote"]["p95_ms"] <= 1000,
            f"5xx: {pr['large_db_cold']['errors_5xx']}",
        )
    tf = tk.get("fleet")
    if tf:
        add(
            "Tekion scale",
            f"Peak-hour planning: {tf['rooftops']} busy real-shaped rooftops, {tf['jobs']:,} jobs",
            f"verified {tf['verified_pct']}%, oracle {tf['oracle_ok_pct']}%, p95 {tf['path_p95_s']} s",
            "100% verified",
            tf["verified_pct"] == 100 and tf["oracle_ok_pct"] == 100,
            f"{tf['recoveries_per_core_hour']} recoveries per core-hour; Tekion peak hour needs ~{tf['tekion_peak_hour']['cores_needed']} cores",
        )
    bud = scale.get("budget_scale_1000", [])
    if bud:
        add(
            "Scale",
            "More time helps at 1,000 jobs (broken promises at 4.4 / 15 / 30 s)",
            " / ".join(str(r["broken_pravex"]) for r in bud) + f" (advisor {bud[0]['broken_advisor']})",
            "monotone",
            all(bud[i + 1]["broken_pravex"] <= bud[i]["broken_pravex"] for i in range(len(bud) - 1)),
        )
    for key, lr in load_r.items():
        stress = lr.get("profile") == "stress"
        prof = f"{lr.get('profile')}{', planner workers' if lr.get('async_jobs') else ''}"
        add(
            "Load",
            f"API on PostgreSQL, {key} ({lr['duration_s']} s)",
            f"{lr['requests']:,} requests, {lr['throughput_rps']} req/s, errors {lr['error_rate_pct']}%",
            "errors < 0.1%",
            lr["error_rate_pct"] < 0.1,
            f"{lr.get('recoveries_shed_503', 0)} recoveries told to retry (503)",
        )
        add("Load", f"Screen reads p95 / p99 ({prof})", f"{lr['read_p95_ms']} / {lr['read_p99_ms']} ms", "p95 <= 500 ms", lr["read_p95_ms"] <= 500)
        rec = lr["routes"].get("/api/v1/recovery/run") or lr["routes"].get("recovery (queued, end to end)")
        if rec:
            add(
                "Load",
                f"Recovery p50 / p95 ({prof})",
                f"{rec['p50_ms'] / 1000:.1f} / {rec['p95_ms'] / 1000:.1f} s ({lr['recoveries']} runs, {lr['commits']} commits)",
                "reported" if stress else "p95 <= 10 s",
                None if stress else rec["p95_ms"] <= 10_000,
                "request to result through the job queue, 2 workers" if lr.get("async_jobs") else "queued behind other recoveries on 2 cores",
            )
        if lr.get("server_peak_rss_mb"):
            add("Load", f"Server peak memory ({prof})", f"{lr['server_peak_rss_mb']} MB", "<= 2,048 MB", lr["server_peak_rss_mb"] <= 2048)

    # ---------------------------------------------------------------- synthetic benchmark: holdout vs development days
    for fname, split in (("benchmark_results.json", "holdout"), ("benchmark_dev.json", "development")):
        b = load(fname)
        o = b.get("overall")
        if not o:
            continue
        lab = f"{split} days (seeds {b.get('start_seed', '?')}+, n={o['n']})"
        b2, b3, b4 = o["B2_advisor_rule"], o["B3_best_rule"], o.get("B4_ATC_literature")
        add(
            "Synthetic benchmark",
            f"Promise breaks prevented vs advisor rule, {lab}",
            f"{b2['breaks_prevented_pct']}% (95% CI {b2['breaks_prevented_ci95'][0]}-{b2['breaks_prevented_ci95'][1]})",
            ">= 30%, CI above 0",
            b2["breaks_prevented_pct"] >= 30 and b2["breaks_prevented_ci95"][0] > 0,
            f"never more broken than advisor on {b2['pravex_no_more_broken_pct']}% of days",
        )
        add(
            "Synthetic benchmark",
            f"Modelled cost vs best of the rules, {lab}",
            f"-{b3['cost_reduction_pct']}% (saving ${b3['mean_saving_usd']:,.0f}/day, CI {b3['saving_ci95'][0]:,.0f}-{b3['saving_ci95'][1]:,.0f})",
            "saving CI above 0",
            b3["saving_ci95"][0] > 0,
        )
        if b4:
            add(
                "Synthetic benchmark",
                f"Vs ATC literature rule (Vepsalainen-Morton), {lab}",
                f"breaks prevented {b4['breaks_prevented_pct']}%, cost -{b4['cost_reduction_pct']}%",
                "PRAVEX no worse on >= 95% of days",
                b4["pravex_no_more_broken_pct"] >= 95,
                f"no more broken on {b4['pravex_no_more_broken_pct']}% of days",
            )
        add(
            "Synthetic benchmark",
            f"Worst-served customer's lateness (median day), {lab}",
            f"advisor {b2['worst_late_min_median']} min -> PRAVEX {o['pravex_worst_late_min_median']} min",
            "no worse",
            o["pravex_worst_late_min_median"] <= b2["worst_late_min_median"],
        )
        add(
            "Synthetic benchmark",
            f"Promise savings captured vs a 30 s search, {lab}",
            f"{o['promise_capture_vs_ref_pct']}% (CI {o['promise_capture_vs_ref_ci95'][0]}-{o['promise_capture_vs_ref_ci95'][1]})",
            ">= 85%",
            o["promise_capture_vs_ref_pct"] >= 85,
            f"verified {o['verified_pct']}%, p95 {o['time_p95_s']} s",
        )
    cal = load("quote_calibration_results.json").get("targets", {}).get("0.9")
    if cal:
        add(
            "Promise Quote (VW)",
            "Calibrated 90% promise kept on held-out days",
            f"{cal['kept_calibrated_pct']}% (CI {cal['kept_calibrated_ci95'][0]}-{cal['kept_calibrated_ci95'][1]}); uncalibrated {cal['kept_uncalibrated_pct']}%",
            "90% +- 3 pt",
            abs(cal["kept_calibrated_pct"] - 90) <= 3,
            f"promise {cal['promise_earlier_min_median']} min earlier for {cal['promises_earlier_pct']}% of vehicles",
        )

    # ---------------------------------------------------------------- scorecard (synthetic benchmark, confidence, intake)
    sc = (D / "SCORECARD.md").read_text() if (D / "SCORECARD.md").exists() else ""
    n_pass, n_fail = len(re.findall(r"\*\*PASS\*\*", sc)), len(re.findall(r"\*\*FAIL\*\*", sc))
    if sc:
        add(
            "Synthetic benchmark",
            "Scorecard rows passing (promises, money, speed, Promise Confidence, intake, repair-order import)",
            f"{n_pass} of {n_pass + n_fail}",
            "all",
            n_fail == 0,
            "see SCORECARD.md",
        )

    gated = [r for r in rows if "**PASS**" in r or "**FAIL**" in r]
    passed = sum("**PASS**" in r for r in gated)
    out = [
        "# PRAVEX test report",
        "",
        "Every check a team would run before real users touch the system: correctness against an independent oracle and proven optima,",
        "scenario and golden-kernel tests, security and resilience, scale from 30 to 200,000 jobs, load on the API, public real-world data,",
        "and the business impact that data implies. Generated by `python benchmarks/build_test_report.py` from the result files.",
        "",
        f"**{passed} of {len(gated)} gated checks pass ({100 * passed / max(1, len(gated)):.1f}%).**",
        "",
        "| Area | Check | Result | Target | Status | Note |",
        "| --- | --- | --- | --- | --- | --- |",
        *rows,
        "",
    ]
    if fails:
        out += (
            ["## What did not reach the target, and why", ""]
            + [f"- {f}" for f in fails]
            + ["", "It is explained in the section below." if len(fails) == 1 else "Each is explained in the section below.", ""]
        )
    out += ["## Test suites", "", "| Database | Suite | Passed | Failed | Skipped | Time |", "| --- | --- | --- | --- | --- | --- |", *suite_lines, ""]
    tail = ROOT / "benchmarks" / "templates" / "test_report_notes.md"
    if tail.exists():
        out += [tail.read_text()]
    (D / "TEST_REPORT.md").write_text("\n".join(out) + "\n")
    print("\n".join(out[: 12 + len(rows)]))


if __name__ == "__main__":
    main()
