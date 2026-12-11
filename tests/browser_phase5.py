from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


BASE_URL = os.getenv("BHARATOPS_URL", "http://127.0.0.1:8765")
EDGE_PATH = os.getenv("BHARATOPS_EDGE_PATH", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
REVIEWER_USERNAME = os.getenv("BHARATOPS_REVIEWER_USERNAME", "")
REVIEWER_PASSWORD = os.getenv("BHARATOPS_REVIEWER_PASSWORD", "")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_INVOICE = PROJECT_ROOT / "data" / "synthetic" / "sample-invoice.txt"
EVIDENCE_DIR = PROJECT_ROOT / "docs" / "evidence"


def run() -> dict[str, object]:
    if not REVIEWER_USERNAME or not REVIEWER_PASSWORD:
        raise RuntimeError("Set isolated test reviewer credentials in the environment before running this test.")
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=EDGE_PATH)
        page = browser.new_page(viewport={"width": 1365, "height": 900}, device_scale_factor=1)
        page.on("dialog", lambda dialog: dialog.accept())
        page.on("response", lambda response: print(f"HTTP_ERROR {response.status} {response.url}") if response.status >= 400 else None)
        for _ in range(3):
            page.goto(BASE_URL, wait_until="networkidle", timeout=30000)
            if page.locator("#api-state.ok").count():
                break
            page.wait_for_timeout(500)
        page.get_by_role("heading", name="Procurement overview").wait_for()
        if not page.locator("#api-state.ok").count():
            raise AssertionError(f"Dashboard loaded but API stayed unavailable: {page.locator('#api-state').inner_text()}")
        page.screenshot(path=str(EVIDENCE_DIR / "phase5-dashboard-desktop.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(250)
        page.screenshot(path=str(EVIDENCE_DIR / "phase5-dashboard-mobile.png"), full_page=True)
        page.set_viewport_size({"width": 1365, "height": 900})

        page.locator("#invoice-file").set_input_files(str(SAMPLE_INVOICE))
        page.get_by_role("button", name="Upload invoice").click()
        page.locator("#upload-state").get_by_text("Stored inv-upload-").wait_for(timeout=10000)
        uploaded_id = page.locator("#invoice-id").input_value()
        page.get_by_role("button", name="Run checks").click()
        page.locator("#result .status.MATCHED").wait_for(timeout=10000)
        matched_run_id = page.locator("#result code").inner_text()

        page.get_by_role("button", name="Request human approval").click()
        page.locator(".approval-card .status.PENDING").wait_for(timeout=10000)
        page.locator("#reviewer-username").fill(REVIEWER_USERNAME)
        page.locator("#reviewer-password").fill(REVIEWER_PASSWORD)
        page.get_by_role("button", name="Sign in").click()
        page.get_by_text(f"Signed in as {REVIEWER_USERNAME}.").wait_for(timeout=10000)
        page.locator(".approval-card [data-decision='reject']").click()
        page.locator(".approval-card").wait_for(state="detached", timeout=10000)
        page.get_by_role("button", name="Request human approval").click()
        page.locator(".approval-card .status.PENDING").wait_for(timeout=10000)
        page.locator(".approval-card [data-decision='approve']").click()
        page.locator(".approval-card").wait_for(state="detached", timeout=10000)

        if os.getenv("BHARATOPS_BROWSER_SKIP_AGENTS") == "1":
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(250)
            mobile_layout = page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
            return {
                "browser": "Microsoft Edge via Playwright",
                "dashboard_loaded": True,
                "synthetic_upload": uploaded_id,
                "matching": "MATCHED",
                "approval_visible": True,
                "authenticated_rejection": "REJECTED",
                "authenticated_approval": "APPROVED",
                "agent_roles_visible": "SKIPPED_BY_FLAG",
                "mcp_usage_visible": "SKIPPED_BY_FLAG",
                "final_report_visible": "SKIPPED_BY_FLAG",
                "mobile_no_horizontal_overflow": mobile_layout,
                "matched_run_id": matched_run_id,
                "screenshots": ["docs/evidence/phase5-dashboard-desktop.png", "docs/evidence/phase5-dashboard-mobile.png"],
            }

        page.locator("#invoice-id").fill("inv-amount-002")
        page.get_by_role("button", name="Run checks").click()
        page.locator("#result .status.NEEDS_INVESTIGATION").wait_for(timeout=10000)
        page.get_by_role("button", name="Run five specialist agents").click()
        page.locator("#agent-status").wait_for(timeout=300000)
        page.wait_for_function("document.querySelector('#agent-status')?.textContent === 'COMPLETED'", timeout=300000)
        role_count = page.locator("#agent-results .agent-list li").count()
        if role_count != 5:
            raise AssertionError(f"Expected five visible agent roles, got {role_count}")
        agent_text = page.locator("#agent-results").inner_text()
        if "Report:" not in agent_text:
            raise AssertionError("Final agent report summary was not rendered")
        mcp_visible = "MCP:" in agent_text
        if not mcp_visible:
            raise AssertionError("MCP tool usage was not visible in the completed agent report")

        page.locator("#invoice-id").fill("inv-does-not-exist")
        page.get_by_role("button", name="Run checks").click()
        page.locator("#run-error").wait_for(state="visible", timeout=10000)
        understandable_error = "not found" in page.locator("#run-error").inner_text().lower()
        if not understandable_error:
            raise AssertionError("Unknown invoice error message was not understandable")

        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(250)
        mobile_layout = page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
        return {
            "browser": "Microsoft Edge via Playwright",
            "dashboard_loaded": True,
            "synthetic_upload": uploaded_id,
            "matching": "MATCHED",
            "approval_visible": True,
            "authenticated_rejection": "REJECTED",
            "authenticated_approval": "APPROVED",
            "agent_roles_visible": role_count,
            "mcp_usage_visible": mcp_visible,
            "final_report_visible": True,
            "error_message_understandable": understandable_error,
            "mobile_no_horizontal_overflow": mobile_layout,
            "matched_run_id": matched_run_id,
            "screenshots": [
                "docs/evidence/phase5-dashboard-desktop.png",
                "docs/evidence/phase5-dashboard-mobile.png",
            ],
        }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
