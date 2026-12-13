"""Capture comparative sur les fixtures de recette, sans accès aux microservices."""
import argparse
from pathlib import Path
from browser import session
from playwright.sync_api import expect, sync_playwright

sizes = {"desktop": (1440, 900), "tablette": (768, 1024), "mobile": (375, 812)}
parser = argparse.ArgumentParser()
parser.add_argument("phase", choices=["avant", "apres"])
parser.add_argument("--url", default="http://127.0.0.1:4179")
args = parser.parse_args()
output = Path(__file__).resolve().parents[1] / "qa" / "observatory" / args.phase
output.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for device, (width, height) in sizes.items():
        for theme in ("dark", "light"):
            context, page, backend, errors = session(browser, args.url, dict(width=width, height=height), theme, True)
            for route in ("assistant", "dashboard", "decisions", "monitoring"):
                if route == "decisions":
                    page.goto(args.url + "/assistant")
                    page.get_by_role("button", name="Produits à retirer").click()
                    expect(page.locator(".chat-trace")).to_be_visible()
                page.goto(args.url + "/" + route, wait_until="networkidle")
                page.evaluate("document.fonts.ready")
                expect(page.locator("h1").first).to_be_visible()
                if route == "monitoring":
                    expect(page.get_by_role("button", name="Actualiser")).to_be_enabled()
                page.screenshot(path=output / f"{route}-{device}-{theme}.png", full_page=True, animations="disabled")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (route, device, theme)
                assert not errors, errors
            context.close()
