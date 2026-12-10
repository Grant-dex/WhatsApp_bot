"""Capture README screenshots from a console seeded with seed_showcase.py.

The screenshots show the UI as it looks when the WhatsApp bridge is connected.
Because screenshots are taken without a real WhatsApp login, the bridge status
returned to the browser is stubbed as "connected"; nothing is sent anywhere.

Usage:
    python tests/ui/capture_showcase.py --email demo@example.com --password '...' [--base http://localhost:8080]
"""
import argparse
import json
import shutil
from pathlib import Path

from playwright.sync_api import Route, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "screenshots"
CONNECTED = {"online": True, "authenticated": True, "phone": "+00 000 0000", "qr_pending": False,
             "recent_events": []}


def stub_bridge(route: Route) -> None:
    response = route.fetch()
    data = response.json()
    if route.request.url.endswith("/admin/api/bridge"):
        data = {**data, **CONNECTED}
    elif isinstance(data, dict) and isinstance(data.get("bridge"), dict):
        data["bridge"] = {**data["bridge"], **CONNECTED}
    route.fulfill(response=response, body=json.dumps(data), content_type="application/json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--base", default="http://localhost:8080")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        exe = shutil.which("chromium") or shutil.which("google-chrome")
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        page.route("**/admin/api/bridge", stub_bridge)
        page.route("**/admin/api/dashboard", stub_bridge)

        login = page.request.post(f"{args.base}/api/auth/login",
                                  data={"email": args.email, "password": args.password},
                                  headers={"Origin": args.base})
        assert login.ok, login.text()
        page.goto(args.base)
        page.wait_for_selector("#page-dashboard .stats, #page-dashboard .daily-focus")
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / "dashboard.png"))

        page.locator('nav a[data-page="conversations"]').click()
        page.wait_for_selector("#page-conversations.active .chat-item")
        page.locator(".chat-item", has_text="Omar").first.click()
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / "conversations.png"))

        page.locator('nav a[data-page="product-docs"]').click()
        page.wait_for_selector("#page-product-docs.active h1")
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / "product-docs.png"))
        browser.close()
    print("saved to", OUT)


if __name__ == "__main__":
    main()
