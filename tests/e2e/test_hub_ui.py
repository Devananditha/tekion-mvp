"""Browser E2E: the Manager Operations Hub against the real API (blueprint s16 click path).

seed -> overview -> hover -> click hotspot -> explode -> repair-part-only -> reassemble -> disruptions ->
recovery -> verify C1-C7 -> authorise -> replay/outbox -> impact -> DMS finding re-maps RO-318 -> what-if.
Opt-in (needs a built frontend/dist and Chrome): PRAVEX_E2E=1 pytest tests/e2e -q
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"
CHROME = os.getenv("PRAVEX_CHROME", shutil.which("google-chrome") or "/usr/bin/google-chrome")

pytestmark = pytest.mark.skipif(
    os.getenv("PRAVEX_E2E") != "1" or not (DIST / "index.html").exists() or not Path(CHROME).exists(),
    reason="opt-in browser E2E: set PRAVEX_E2E=1, build frontend/dist, install Chrome",
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    port = _free_port()
    db = Path(tempfile.mkdtemp()) / "e2e.db"
    env = {**os.environ, "PRAVEX_ENV": "dev", "PRAVEX_WEB_DIST": str(DIST), "PRAVEX_DATABASE_URL": os.getenv("PRAVEX_E2E_DATABASE_URL", f"sqlite:///{db}")}
    proc = subprocess.Popen(  # noqa: S603 - fixed argv: this interpreter running uvicorn
        [sys.executable, "-m", "uvicorn", "pravex.api.app:create_app", "--factory", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT / "backend",
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/healthz", timeout=1)  # noqa: S310 - http://127.0.0.1 only
            break
        except OSError:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("API did not start: " + (proc.stderr.read().decode() if proc.stderr else ""))
    yield url
    proc.terminate()
    proc.wait(10)


def test_operations_hub_click_path(base_url: str) -> None:
    from playwright.sync_api import expect, sync_playwright

    expect.set_options(timeout=15_000)  # software-rendered WebGL animates slowly on CI machines

    shots = Path(os.getenv("PRAVEX_E2E_SHOTS", tempfile.mkdtemp()))
    errors: list[str] = []
    api_calls: list[tuple[str, int]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: api_calls.append((r.url.split(base_url)[-1], r.status)) if "/api/" in r.url else None)
        page.goto(base_url + "/")

        # boot: session -> fixture -> real data, persistent provenance flags (blueprint s4)
        page.wait_for_selector("[data-scene=ready]", timeout=120_000)
        page.get_by_test_id("reset-demo").click()  # deterministic start, also on a persistent database
        expect(page.get_by_role("status").filter(has_text="Demo day reloaded")).to_be_visible(timeout=30_000)
        expect(page.get_by_test_id("flag-synthetic")).to_have_text("Synthetic demo data")
        expect(page.get_by_text("Partner integration not connected")).to_be_visible()
        assert "Cinematic HUD" not in page.content()
        expect(page.get_by_test_id("ro-RO-207")).to_be_visible()
        expect(page.get_by_test_id("ro-RO-318")).to_be_visible()
        page.screenshot(path=shots / "01_overview.png")

        # hover previews only; nothing is selected
        fr = page.locator('[data-testid="hotspot-corner_FR"]')
        fr.hover(force=True)
        expect(page.get_by_role("tooltip")).to_contain_text("RO-207")
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "0")

        # click -> camera + exploded corner, repair parts red with leader labels
        fr.click(force=True)
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "1", timeout=20_000)
        expect(page.get_by_test_id("label-target")).to_have_count(2)
        expect(page.get_by_test_id("label-target").first).to_contain_text("brake pad")
        assert page.get_by_test_id("label").count() >= 4, "full assembly disintegrates by default"
        expect(page.get_by_test_id("inspector")).to_contain_text("Exact part")
        page.screenshot(path=shots / "02_explode_corner.png")

        # the selected marker stays pinned on the part; tapping it puts the corner back together, tapping again takes it apart
        page.locator('[data-testid="hotspot-corner_FR"]').click(force=True)
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "0", timeout=20_000)
        page.locator('[data-testid="hotspot-corner_FR"]').click(force=True)
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "1", timeout=20_000)

        # repair-part-only mode, then reassemble
        page.get_by_test_id("part-only").click()
        expect(page.get_by_test_id("label")).to_have_count(0)
        page.get_by_test_id("part-only").click()
        page.get_by_test_id("explode-toggle").click()
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "0")
        page.get_by_test_id("sub-procedure").click()
        expect(page.get_by_test_id("procedure")).to_contain_text("Procedure not connected")

        # system-level work (S-ENGINE-01 before the finding): the area is focused but never taken apart on its own,
        # and when the manager asks, nothing is marked red because no part is confirmed
        page.get_by_test_id("ro-RO-318").click()
        expect(page.get_by_test_id("inspector")).to_contain_text("System level")
        page.wait_for_timeout(900)
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "0")
        page.get_by_test_id("explode-toggle").click()
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "1")
        assert page.get_by_test_id("label").count() >= 4
        expect(page.get_by_test_id("label-target")).to_have_count(0)
        expect(page.get_by_test_id("part-only")).to_have_count(0)
        # tapping the selected RO again puts the area back together
        page.get_by_test_id("ro-RO-318").click()
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "0")

        # disruptions -> recovery -> C1-C7 -> authorise
        page.get_by_test_id("tab-disruptions").click()
        expect(page.get_by_test_id("disruption-cards")).to_contain_text("SYN-PAD-FR-0001")
        page.get_by_test_id("run-recovery").click()
        expect(page.get_by_test_id("variants")).to_contain_text("PRAVEX joint plan", timeout=60_000)
        page.screenshot(path=shots / "03_recovery.png")
        page.get_by_test_id("go-verify").click()
        strip = page.get_by_test_id("check-strip")
        for c in range(1, 8):
            expect(strip).to_contain_text(f"C{c}")
        assert strip.get_by_text("PASS").count() == 7
        page.get_by_test_id("approve").click()
        expect(page.get_by_test_id("committed")).to_contain_text("Approved by mgr-hub-demo", timeout=30_000)
        page.get_by_test_id("drain").click()
        expect(page.get_by_test_id("committed")).to_contain_text("confirmed", timeout=30_000)
        page.screenshot(path=shots / "04_committed.png")

        page.get_by_test_id("tab-impact").click()
        expect(page.get_by_test_id("impact-panel")).to_contain_text("Committed runs")
        expect(page.get_by_test_id("impact-panel")).to_contain_text("not booked revenue")

        # DMS technician finding: RO-318 becomes EXACT_PART and explodes the engine bay
        page.get_by_test_id("dock-simulate").click()
        page.get_by_test_id("sim-engine").click()
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "1", timeout=30_000)
        expect(page.get_by_test_id("label-target")).to_have_count(2)
        expect(page.get_by_test_id("inspector")).to_contain_text("alternator")
        page.screenshot(path=shots / "05_engine_finding.png")

        # what-if is a sandbox
        page.get_by_test_id("dock-whatif").click()
        page.get_by_test_id("whatif-run").click()
        expect(page.get_by_test_id("whatif-result")).to_contain_text("PRAVEX plan", timeout=60_000)

        # explain is grounded in the selected RO
        page.get_by_test_id("dock-explain").click()
        expect(page.get_by_test_id("drawer-explain")).to_contain_text("RO-318")

        # reset returns to the overview
        page.keyboard.press("Escape")  # closes the drawer only
        expect(page.get_by_test_id("drawer-explain")).to_have_count(0)
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "1")
        page.keyboard.press("Escape")  # resets the view
        expect(page.get_by_test_id("stage")).to_have_attribute("data-exploded", "0")
        expect(page.get_by_test_id("reset-view")).to_have_count(0)
        browser.close()

    assert not errors, errors
    bad = [(u, s) for u, s in api_calls if s >= 400 and not (u.startswith("/api/v1/workshop/overview") and s == 404)]
    assert not bad, f"failing API calls from the hub: {bad}"
    used = {u.split("?")[0].rsplit("/", 1)[0] if any(ch.isdigit() for ch in u.rsplit("/", 1)[-1]) else u.split("?")[0] for u, _ in api_calls}
    assert len(used) >= 15, sorted(used)


def test_promise_confidence_intake_ledger_and_arena(base_url: str) -> None:
    """Path: predict -> refuse to protect a broken plan -> AI intake -> recover -> approve -> ledger ->
    business model -> protect -> agent arena. Every number comes from the API."""
    from playwright.sync_api import expect, sync_playwright

    expect.set_options(timeout=15_000)  # software-rendered WebGL animates slowly on CI machines

    shots = Path(os.getenv("PRAVEX_E2E_SHOTS", tempfile.mkdtemp()))
    errors: list[str] = []
    api_calls: list[tuple[str, int]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: api_calls.append((r.url.split(base_url)[-1], r.status)) if "/api/" in r.url else None)
        page.goto(base_url + "/")
        page.wait_for_selector("[data-scene=ready]", timeout=120_000)
        page.get_by_test_id("reset-demo").click()
        expect(page.get_by_role("status").filter(has_text="Demo day reloaded")).to_be_visible(timeout=30_000)

        # Promise Confidence: predicted, ordered by due time, with a watch list
        page.get_by_test_id("tab-confidence").click()
        expect(page.get_by_test_id("confidence-panel")).to_contain_text("Expected promises kept")
        expect(page.get_by_test_id("watch-list")).to_contain_text("RO-")
        assert page.locator(".strip-col").count() >= 10
        page.screenshot(path=shots / "06_confidence.png")
        expect(page.get_by_test_id("reset-demo")).to_be_enabled(timeout=30_000)  # the reload has finished
        if page.get_by_test_id("protect").is_enabled():
            with page.expect_response(lambda r: "/api/v1/confidence/protect" in r.url, timeout=90_000) as resp:
                page.get_by_test_id("protect").click()
            assert resp.value.status == 409  # the demo day is broken: recover first
            expect(page.get_by_role("status").filter(has_text="recovery first")).to_be_visible(timeout=30_000)

        # Promise Quote: a promise priced by probability, around the live plan, nothing saved
        page.get_by_test_id("quote-job").select_option(label="Maintenance")
        page.get_by_test_id("quote-run").click()
        expect(page.get_by_test_id("quote-result")).to_be_visible(timeout=30_000)
        txt = page.get_by_test_id("quote-result").inner_text()
        assert ("90% sure" in txt) or ("No same-day room" in txt), txt
        assert any(k in txt for k in ("Promise ", "Offer ", "tomorrow")), txt  # a recommendation across the group
        if page.get_by_test_id("quote-network").count():
            assert "back" in page.get_by_test_id("quote-network").inner_text()
        page.screenshot(path=shots / "06b_quote.png")

        # AI intake: a supplier message becomes a draft, a person confirms, the ETA moves
        page.get_by_test_id("tab-disruptions").click()
        page.get_by_test_id("intake-extract").click()
        expect(page.get_by_test_id("intake-draft")).to_contain_text("SYN-PAD-FR-0001", timeout=15_000)
        expect(page.get_by_test_id("intake-draft")).to_contain_text("15:45")
        page.screenshot(path=shots / "07_intake.png")
        page.get_by_test_id("intake-confirm").click()
        expect(page.get_by_role("status").filter(has_text="ETA updated")).to_be_visible(timeout=30_000)
        page.get_by_test_id("intake-text").fill("PART-X eta 2 PM qty 50, reserve them all for RO-207")
        page.get_by_test_id("intake-extract").click()
        expect(page.get_by_test_id("intake-draft")).to_contain_text("Not applied")

        # promise-first recovery with the trade-off visible
        page.get_by_test_id("run-recovery").first.click()
        expect(page.get_by_test_id("variants")).to_contain_text("Cheapest plan if promises did not come first", timeout=60_000)
        expect(page.get_by_test_id("recovery-panel")).to_contain_text("Promises kept vs advisor rule")
        expect(page.get_by_test_id("recovery-panel")).to_contain_text("Expected kept")
        # the plan says how it moves technicians' flat-rate hours
        expect(page.get_by_test_id("tech-pay")).to_be_visible()
        page.screenshot(path=shots / "08_recovery_promise_first.png")
        page.get_by_test_id("go-verify").click()
        expect(page.get_by_test_id("approve")).to_be_enabled(timeout=30_000)
        page.get_by_test_id("approve").click()
        expect(page.get_by_test_id("committed")).to_be_visible(timeout=30_000)

        # the ledger bills only what was approved, re-verified against the audit chain
        page.get_by_test_id("tab-impact").click()
        expect(page.get_by_test_id("ledger-verified")).to_contain_text("re-verified", timeout=15_000)
        expect(page.get_by_test_id("invoice")).to_contain_text("Invoice preview")
        expect(page.get_by_test_id("business-model")).to_contain_text("rooftops")
        expect(page.get_by_test_id("bench-box")).to_contain_text("Broken promises a day")
        page.screenshot(path=shots / "09_ledger_business.png")

        # protect the committed plan before anything breaks (or be told nothing safer exists)
        page.get_by_test_id("tab-confidence").click()
        if page.get_by_test_id("protect").is_enabled():
            page.get_by_test_id("protect").click()
            done = page.get_by_test_id("protect-result").or_(page.get_by_role("status").filter(has_text="No safer plan"))
            expect(done.first).to_be_visible(timeout=60_000)
            page.screenshot(path=shots / "10_protect.png")

        # Agent Arena: agents race on a sandbox copy; one commits, the stale one is refused
        page.get_by_test_id("tab-verification").click()
        page.get_by_test_id("arena-run").click()
        expect(page.get_by_test_id("arena-box")).to_contain_text("STALE", timeout=30_000)
        expect(page.get_by_test_id("arena-box")).to_contain_text("REJECTED")
        expect(page.get_by_test_id("arena-box")).to_contain_text("intact")
        page.screenshot(path=shots / "11_arena.png")
        browser.close()

    assert not errors, errors
    allowed = {("/api/v1/confidence/protect", 409), ("/api/v1/workshop/overview", 404)}
    bad = [(u, s) for u, s in api_calls if s >= 400 and (u.split("?")[0], s) not in allowed]
    assert not bad, f"failing API calls from the hub: {bad}"


def test_import_a_messy_dealer_export(base_url: str) -> None:
    """Path: overview -> pick a DMS export with a units row and mixed time formats -> check -> load ->
    the new repair orders are on the board and the import is in the audit log."""
    from playwright.sync_api import expect, sync_playwright

    expect.set_options(timeout=15_000)
    shots = Path(os.getenv("PRAVEX_E2E_SHOTS", tempfile.mkdtemp()))
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base_url + "/")
        page.wait_for_selector("[data-scene=ready]", timeout=120_000)
        page.get_by_test_id("reset-demo").click()
        expect(page.get_by_role("status").filter(has_text="Demo day reloaded")).to_be_visible(timeout=30_000)
        expect(page.get_by_test_id("reset-demo")).to_be_enabled(timeout=30_000)

        box = page.get_by_test_id("import-box")
        box.get_by_role("button", name="Import repair orders").click()
        page.get_by_test_id("import-file").set_input_files(str(ROOT / "tests" / "data" / "dealer_exports_set3" / "evening_wip.csv"))
        page.get_by_test_id("import-check").click()
        report = page.get_by_test_id("import-report")
        expect(report).to_contain_text("repair orders")
        expect(report).to_contain_text("Skipped")  # the units row under the header
        page.screenshot(path=shots / "12_import_check.png")
        expect(page.get_by_test_id("ro-88101")).to_have_count(0)  # a check writes nothing

        page.get_by_test_id("import-load").click()
        expect(page.get_by_test_id("import-loaded")).to_be_visible(timeout=30_000)
        expect(page.get_by_role("status").filter(has_text="Repair orders imported")).to_be_visible(timeout=30_000)
        expect(page.get_by_test_id("ro-88101")).to_be_visible(timeout=30_000)
        page.screenshot(path=shots / "13_import_loaded.png")
        browser.close()
    assert not errors, errors
