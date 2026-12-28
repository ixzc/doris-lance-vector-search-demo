#!/usr/bin/env python3
"""Record the hybrid-search comparison video (article 2).

One query — "smartphone sales growth" — through all three modes:
Semantic → BM25 → Hybrid. Shows why fusion matters: the corpus predates the
word "smartphone", so BM25 alone drifts to keyword-literal misses.

Usage: python3 demo-scripts/record_hybrid.py [app_url]
Output: assets/hybrid-demo.mp4
"""

import pathlib
import shutil
import subprocess
import sys

from playwright.sync_api import sync_playwright

APP_URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
TMP = ASSETS / ".raw"
TMP.mkdir(exist_ok=True)

QUERY = "smartphone sales growth"


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            record_video_dir=str(TMP),
            record_video_size={"width": 1440, "height": 900},
            device_scale_factor=2,
        )
        page = ctx.new_page()
        page.goto(APP_URL)
        page.wait_for_selector("#q")
        page.wait_for_timeout(1800)

        # type the query once, leisurely
        page.click("#q")
        for ch in QUERY:
            page.keyboard.type(ch, delay=65)
        page.wait_for_timeout(400)

        for mode, pause in [("semantic", 4500), ("bm25", 4500), ("hybrid", 6000)]:
            page.click(f'.mode button[data-mode="{mode}"]')
            page.wait_for_timeout(350)
            page.click("button.go")
            page.wait_for_selector("article.hit", timeout=30000)
            page.wait_for_timeout(pause * 2 // 3)
            page.evaluate("window.scrollBy({top: 300, behavior: 'smooth'})")
            page.wait_for_timeout(pause // 3)
            page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
            page.wait_for_timeout(600)

        page.wait_for_timeout(1200)
        ctx.close()
        browser.close()

    raw = max(TMP.glob("*.webm"), key=lambda f: f.stat().st_mtime)
    out = ASSETS / "hybrid-demo.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(raw), "-c:v", "libx264", "-crf", "20",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
        check=True, capture_output=True,
    )
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"recorded {out}")


if __name__ == "__main__":
    run()
