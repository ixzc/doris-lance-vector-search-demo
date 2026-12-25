#!/usr/bin/env python3
"""Record the Web UI demo with Playwright.

Drives a real Chromium through the semantic-search UI and captures video.
Usage: python3 demo-scripts/record_ui.py [app_url]
Output: assets/ui-demo.mp4 (converted from webm via ffmpeg)
"""

import pathlib
import shutil
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

APP_URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8180"
ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
TMP_VIDEO_DIR = ROOT / "assets" / ".raw"
ASSETS.mkdir(exist_ok=True)
TMP_VIDEO_DIR.mkdir(exist_ok=True)

SCENES = [
    # (query, category chip, pause_ms while reading results)
    ("space exploration and rocket launches", None, 3500),
    ("space exploration and rocket launches", "Sci/Tech", 3500),
    ("stock market rally and corporate earnings", "Business", 3500),
]

BM25_SCENE = ("climate change summit", 3000)


def human_type(page, selector, text):
    page.click(selector)
    for ch in text:
        page.keyboard.type(ch, delay=55)


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            record_video_dir=str(TMP_VIDEO_DIR),
            record_video_size={"width": 1440, "height": 900},
            device_scale_factor=2,
        )
        page = context.new_page()
        page.goto(APP_URL)
        page.wait_for_selector("#q")
        page.wait_for_timeout(1800)  # let fonts + stats settle

        for query, category, pause in SCENES:
            if category:
                page.click(f'.chip[data-cat="{category}"]')
                page.wait_for_timeout(400)
            human_type(page, "#q", query)
            page.wait_for_timeout(300)
            page.click("button.go")
            page.wait_for_selector("article.hit", timeout=30000)
            page.wait_for_timeout(pause)
            page.fill("#q", "")
            if category:
                page.click('.chip[data-cat="All"]')
                page.wait_for_timeout(300)

        # BM25 mode
        page.click('.mode button[data-mode="bm25"]')
        page.wait_for_timeout(400)
        human_type(page, "#q", BM25_SCENE[0])
        page.click("button.go")
        page.wait_for_selector("article.hit", timeout=30000)
        page.wait_for_timeout(BM25_SCENE[1])
        page.click('.mode button[data-mode="semantic"]')

        # closing beat: scroll to top, hold on the masthead
        page.fill("#q", "")
        page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
        page.wait_for_timeout(2000)

        context.close()
        browser.close()

    raw = max(TMP_VIDEO_DIR.glob("*.webm"), key=lambda f: f.stat().st_mtime)
    out = ASSETS / "ui-demo.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(raw), "-c:v", "libx264", "-crf", "20",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
        check=True, capture_output=True,
    )
    shutil.rmtree(TMP_VIDEO_DIR, ignore_errors=True)
    print(f"recorded {out}")


if __name__ == "__main__":
    run()
