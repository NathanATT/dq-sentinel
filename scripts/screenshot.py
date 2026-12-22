"""Screenshot the scorecard with a headless browser: python scripts/screenshot.py IN.html OUT.png"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(html: str, png: str) -> None:
    Path(png).parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1120, "height": 900}, device_scale_factor=2)
        page.goto(Path(html).resolve().as_uri())
        page.screenshot(path=png, full_page=False)
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
