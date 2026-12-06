"""Browser E2E: PRAVEX Cabin against the real API.

visit (red parts, honest re-planning message) -> report a problem -> book a slot (seen by the hub API)
-> technician closes the job (DMS sync) -> handover replay (worn red -> new green -> stamp with audit record).
Opt-in like the hub E2E: PRAVEX_E2E=1, built frontend/dist, Chrome.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from tests.e2e.test_hub_ui import CHROME, base_url, pytestmark  # noqa: F401 - shared server fixture and opt-in marker


def test_cabin_report_visit_and_handover(base_url: str) -> None:  # noqa: F811
    from playwright.sync_api import expect, sync_playwright

    shots = Path(os.getenv("PRAVEX_E2E_SHOTS", tempfile.mkdtemp()))
    errors: list[str] = []
    calls: list[tuple[str, int]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        page = browser.new_page(viewport={"width": 1536, "height": 864})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: calls.append((r.url.split(base_url)[-1], r.status)) if "/api/" in r.url else None)
        # start from a fresh demo day so the run is repeatable on a persistent database
        page.request.post(
            base_url + "/api/v1/demo/hub-fixture",
            headers={"Authorization": "Bearer " + page.request.post(base_url + "/api/v1/demo/session").json()["token"]},
            data={},
        )
        page.goto(base_url + "/cabin.html")
        page.wait_for_selector("[data-scene=ready]", timeout=120_000)
        expect(page.get_by_test_id("flag-synthetic")).to_have_text("Synthetic demo data")

        # your visit: the repair parts are marked, and no time from the broken plan is shown
        expect(page.get_by_test_id("holo-label-target")).to_have_count(2, timeout=20_000)
        expect(page.get_by_test_id("promise-message")).to_contain_text("re-planning")
        expect(page.get_by_test_id("panel-promise")).to_contain_text("TBC")
        page.screenshot(path=shots / "cabin_01_visit.png")

        # report a problem -> system-level understanding -> book
        page.get_by_test_id("mode-report").click()
        page.get_by_test_id("symptom").fill("Squeal and rattle from the engine at idle")
        page.get_by_test_id("analyse").click()
        expect(page.get_by_test_id("panel-heard")).to_contain_text("Engine")
        expect(page.get_by_test_id("panel-heard")).to_contain_text("system level")
        page.get_by_test_id("slot").first.click()
        expect(page.get_by_test_id("booked")).to_contain_text("Booked RO-4")
        page.screenshot(path=shots / "cabin_02_booked.png")

        # pickup: the DMS closes the job, then the handover replay
        page.get_by_test_id("cab-ro-RO-207").click()
        page.get_by_test_id("mode-pickup").click()
        page.get_by_test_id("sim-close").click()
        page.get_by_test_id("replay").click()
        expect(page.get_by_test_id("holo-label-target")).to_have_count(2, timeout=10_000)
        expect(page.get_by_test_id("holo-label-fresh")).to_have_count(2, timeout=10_000)
        stamp = page.get_by_test_id("panel-stamp")
        expect(stamp).to_contain_text("Ready for pickup", timeout=15_000)
        expect(stamp).to_contain_text("Audit record")
        page.screenshot(path=shots / "cabin_03_handover.png")
        browser.close()

    assert not errors, errors
    bad = [(u, s) for u, s in calls if s >= 400]
    assert not bad, bad
    assert not any(u.startswith(("/api/v1/state", "/api/v1/workshop", "/api/v1/repair-orders?")) for u, _ in calls if "cabin" not in u), (
        "the cabin reads only cabin routes"
    )
