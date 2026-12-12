"""Load the actual extension with local YouTube and API responses."""

import json
import os
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

extension = Path(__file__).resolve().parents[1] / "extension"
with (
    sync_playwright() as pw,
    tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile,
):
    ctx = pw.chromium.launch_persistent_context(
        profile,
        channel="chromium",
        headless=True,
        executable_path=os.getenv("CHROMIUM_PATH"),
        args=[
            f"--disable-extensions-except={extension}",
            f"--load-extension={extension}",
        ],
    )
    worker = (
        ctx.service_workers[0]
        if ctx.service_workers
        else ctx.wait_for_event("serviceworker")
    )
    origin = "chrome-extension://" + worker.url.split("/")[2]
    page = ctx.new_page()
    ctx.route(
        "https://www.youtube.com/**",
        lambda route: route.fulfill(
            content_type="text/html",
            body='<div id="movie_player"><div class="ytp-right-controls"></div></div>',
        ),
    )
    calls = []

    def gateway(route):
        if route.request.method == "POST":
            data = route.request.post_data_json
            calls.append(data["youtube_url"])
            result = {
                "job_id": str(len(calls)),
                "status": "QUEUED",
                "video_id": calls[-1][-11:],
            }
        else:
            result = {
                "status": "COMPLETED_WITH_WARNINGS",
                "warnings": [{"timestamp_sec": 3}],
                "result": {
                    "notion_page_url": "https://notion.so/test",
                    "frames_requested": 1,
                    "frames_published": 0,
                },
            }
        route.fulfill(content_type="application/json", body=json.dumps(result))

    ctx.route("http://127.0.0.1:8000/**", gateway)
    popup = ctx.new_page()
    popup.goto(origin + "/popup.html")
    popup.locator("#connect").wait_for()
    popup.evaluate("chrome.storage.local.set({auth:{access_token:'test'}})")
    page.goto("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    for key in ("dQw4w9WgXcQ", "abcdefghijk"):
        page.evaluate(
            "id=>{history.pushState({},'', '/watch?v='+id);document.dispatchEvent(new Event('yt-navigate-finish'))}",
            key,
        )
        page.get_by_text("Take Notes").click(timeout=7000)
        page.get_by_text("Queued", exact=False).wait_for(timeout=4000)
        assert calls[-1].endswith(key)
    popup.get_by_text("View in Notion", exact=False).nth(1).wait_for(timeout=8000)
    assert popup.get_by_text("Done with warnings").count() == 2
    popup.locator("#clear").click()
    popup.locator("article").first.wait_for(state="detached")
    ctx.close()
    print("Chromium extension smoke test passed")
