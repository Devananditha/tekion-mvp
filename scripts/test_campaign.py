"""Run every test suite by category and record pass/fail counts for docs/TEST_REPORT.md.

  PYTHONPATH=backend python scripts/test_campaign.py                       # SQLite
  PRAVEX_DATABASE_URL=postgresql+psycopg://... python scripts/test_campaign.py --db postgres
  PRAVEX_E2E=1 python scripts/test_campaign.py --only e2e

Writes docs/test_campaign.json (merged with earlier runs, one entry per database).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = {
    "unit": ["tests/unit"],
    "property (hypothesis)": ["tests/property"],
    "integration (API + kernel + DB)": ["tests/integration"],
    "concurrency": ["tests/concurrency"],
    "adversarial (security + AI intake)": ["tests/adversarial"],
    "schedule correctness (oracle, optima, mutation, metamorphic)": ["tests/production/test_schedule_correctness.py"],
    "scenario catalogue": ["tests/production/test_scenarios.py"],
    "golden kernel invariants K1-K7": ["tests/production/test_golden_kernel.py"],
    "security matrix (routes x roles, JWT, fuzz)": ["tests/production/test_security_matrix.py"],
    "resilience (solver, budget, DB, DMS)": ["tests/production/test_resilience.py"],
    "scale 200k (slow)": ["tests/slow", "-m", "slow"],
    "e2e browser (hub + cabin)": ["tests/e2e"],
}


def run(name: str, args: list[str]) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as f:
        xml = f.name
    t = time.perf_counter()
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}", *args]
    if "-m" not in args:
        cmd += ["-m", "not slow"]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    wall = time.perf_counter() - t
    try:
        root = ET.parse(xml).getroot()
        ts = root if root.tag == "testsuite" else root.find("testsuite")
        assert ts is not None
        tests, fails, errs, skips = (int(ts.get(k, 0)) for k in ("tests", "failures", "errors", "skipped"))
    except (ET.ParseError, AssertionError, FileNotFoundError):
        tests = fails = errs = skips = 0
    passed = tests - fails - errs - skips
    out = {"suite": name, "tests": tests, "passed": passed, "failed": fails + errs, "skipped": skips, "wall_s": round(wall, 1), "exit": p.returncode}
    if fails or errs:
        out["tail"] = p.stdout[-1500:]
    print(f"{name:62s} {passed:4d} passed {fails + errs:3d} failed {skips:3d} skipped  {wall:6.1f}s", flush=True)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite")
    ap.add_argument("--only", default="")
    ap.add_argument("--skip", default="")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "test_campaign.json")
    a = ap.parse_args()
    prev = json.loads(a.out.read_text()) if a.out.exists() else {}
    res = prev.get(a.db, {})
    for name, args in SUITES.items():
        if a.only and a.only not in name:
            continue
        if a.skip and any(s and s in name for s in a.skip.split(",")):
            continue
        res[name] = run(name, args)
    prev[a.db] = res
    a.out.write_text(json.dumps(prev, indent=2))
    tot = sum(r["tests"] - r["skipped"] for r in res.values())
    ok = sum(r["passed"] for r in res.values())
    print(f"TOTAL {ok}/{tot} passed ({100 * ok / max(1, tot):.1f}%) on {a.db}")
