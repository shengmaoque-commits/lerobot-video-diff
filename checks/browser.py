"""Optional offline browser regression for the public UR5 report."""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def verify(path, screenshot=None):
    errors = []
    with sync_playwright() as client:
        browser = client.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(
            locale="en-US", offline=True, viewport={"width": 1160, "height": 858}
        )
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request",
            lambda r: errors.append("External request") if r.url.startswith("http") else None,
        )
        page.goto(path.resolve().as_uri())
        assert not errors, errors
        assert page.locator("#records tr").count() == 28
        assert "Episode #40" in page.locator("#selected").inner_text()
        assert "[3,839, 3,953)" in page.locator("#panels").inner_text()
        if screenshot:
            page.screenshot(path=screenshot)
        page.locator("#next").click()
        assert "#77" in page.locator("#selected").inner_text()
        page.locator("#previous").click()
        page.locator("#camera").select_option("observation.images.image")
        assert page.locator("#records tr").count() == 3
        page.locator("#records tr").last.locator("button").click()
        assert "#921" in page.locator("#selected").inner_text()
        page.set_viewport_size({"width": 375, "height": 820})
        page.locator("#clear").click()
        assert page.evaluate("document.body.scrollWidth") <= 375
        page.locator("#query").fill("305")
        assert page.locator("#records tr").count() == 1
        assert "#305" in page.locator("#selected").inner_text()
        page.locator("#status").select_option("regression")
        assert page.locator("#empty").is_visible()
        assert page.locator("#inspect").is_hidden()
        assert not errors, errors
        browser.close()
    print("Passed offline browser checks, including mobile layout, camera and episode filters.")


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:]))
