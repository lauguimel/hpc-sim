#!/usr/bin/env python3
"""Take screenshots of the hpc-sim dashboard for visual review.

Usage:
    conda run -n hpc-sim python scripts/screenshot.py [--port PORT]

Starts the Trame server, waits for it, captures screenshots, then stops.
Screenshots are saved to screenshots/ directory.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

SCREENSHOTS = Path("screenshots")
DEFAULT_PORT = 18099


def wait_for_server(port: int, timeout: int = 15) -> bool:
    """Poll until server responds or timeout."""
    for _ in range(timeout * 10):
        try:
            urllib.request.urlopen(f"http://localhost:{port}/")
            return True
        except Exception:
            time.sleep(0.1)
    return False


def capture(port: int = DEFAULT_PORT) -> None:
    """Start server, capture screenshots, stop server."""
    SCREENSHOTS.mkdir(exist_ok=True)

    proc = subprocess.Popen(
        [sys.executable, "app/main.py", "--port", str(port), "--db", "cases.db"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        if not wait_for_server(port):
            print("ERROR: Server failed to start within timeout")
            proc.terminate()
            return

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(f"http://localhost:{port}/")
            page.wait_for_load_state("networkidle")
            time.sleep(1.5)  # let Vuetify animations settle

            # 1. Home view
            page.screenshot(path=str(SCREENSHOTS / "home.png"), full_page=True)
            print(f"Saved: {SCREENSHOTS / 'home.png'}")

            # 2. Settings dialog (click hamburger)
            nav_icon = page.locator("button.v-app-bar-nav-icon, .v-app-bar-nav-icon button")
            if nav_icon.count() > 0:
                nav_icon.first.click()
                time.sleep(0.8)
                page.screenshot(path=str(SCREENSHOTS / "settings.png"))
                print(f"Saved: {SCREENSHOTS / 'settings.png'}")
                page.keyboard.press("Escape")
                time.sleep(0.5)

            # 3. Click OPEN button on first project card
            open_btn = page.locator("text=OPEN").first
            if open_btn.is_visible():
                open_btn.click()
                time.sleep(1.5)
                page.screenshot(path=str(SCREENSHOTS / "cases.png"), full_page=True)
                print(f"Saved: {SCREENSHOTS / 'cases.png'}")

            # 4. Expand Overview panel via JS state
            page.evaluate("""() => {
                window.trame.state.set('expanded_case_id', 'rheotool_001');
                window.trame.state.set('expanded_tab', 'overview');
                window.trame.state.set('pending_expand', 'rheotool_001:overview');
            }""")
            time.sleep(3.0)
            page.screenshot(path=str(SCREENSHOTS / "case_overview.png"), full_page=True)
            print(f"Saved: {SCREENSHOTS / 'case_overview.png'}")

            # 5-8. Switch tabs via JS state
            for tab_name in ["convergence", "results", "files", "log"]:
                page.evaluate(f"""() => {{
                    window.trame.state.set('expanded_tab', '{tab_name}');
                    window.trame.state.set('pending_expand', 'rheotool_001:{tab_name}');
                }}""")
                time.sleep(2.0)
                page.screenshot(
                    path=str(SCREENSHOTS / f"case_{tab_name}.png"), full_page=True
                )
                print(f"Saved: {SCREENSHOTS / f'case_{tab_name}.png'}")

            # 9. Close expanded panel before clicking toolbar buttons
            page.evaluate("() => window.trame.state.set('expanded_case_id', null)")
            time.sleep(0.5)

            # 10. Compare convergence
            compare_btn = page.locator("button:has-text('Compare convergence')")
            if compare_btn.count() > 0 and compare_btn.first.is_visible():
                compare_btn.first.click()
                time.sleep(2.0)
                page.screenshot(path=str(SCREENSHOTS / "compare_convergence.png"))
                print(f"Saved: {SCREENSHOTS / 'compare_convergence.png'}")
                page.keyboard.press("Escape")
                time.sleep(0.5)

            # 11. Group filter — click a group chip to test filtering
            group_chip = page.locator(".v-chip:has-text('res_500m')").first
            if group_chip.count() > 0 and group_chip.is_visible():
                group_chip.click()
                time.sleep(0.8)
                page.screenshot(path=str(SCREENSHOTS / "group_filter.png"), full_page=True)
                print(f"Saved: {SCREENSHOTS / 'group_filter.png'}")

            browser.close()
            print(f"\nDone — {len(list(SCREENSHOTS.glob('*.png')))} screenshots in {SCREENSHOTS}/")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Screenshot hpc-sim dashboard")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    capture(port=args.port)
