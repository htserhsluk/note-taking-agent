"""Render the unpacked Library against synthetic fixtures in a temporary profile."""

import os
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

extension = Path("extension").resolve()
sample = {
    "completed": 24,
    "failed": 1,
    "median_seconds": 314,
    "speed": 4.2,
    "samples": 21,
    "resources": {
        "cpu": 42,
        "memory": 51,
        "gpu": 73,
        "vram": 64,
        "capacity": 2,
        "slots": 2,
    },
}
jobs = {}
for i, title in enumerate(
    [
        "Understanding gradient descent",
        "Backpropagation by example",
        "Linear regression from scratch",
    ],
    1,
):
    jobs[str(i)] = {
        "job_id": str(i),
        "created": 4 - i,
        "video_title": title,
        "status": "SUMMARIZING",
        "duration_sec": 1920,
        "progress": 47,
        "eta_seconds": 203,
        "total": 16,
        "units": 7,
        "style": "detailed",
        "control_key": "demo",
    }
jobs["2"].update(status="QUEUED", progress=0, eta_seconds=None, total=0)


def finish(key):
    jobs[key].update(
        status="COMPLETED",
        progress=100,
        result={"frames_published": 8, "notion_page_url": "https://notion.so/example"},
    )


def respond(route):
    parts = route.request.url.split("/")
    if parts[-1] == "insights":
        route.fulfill(json=sample)
    elif "jobs" in parts:
        if parts[-1] == "control":
            job = jobs[parts[-2]]
            job["priority"] = 1
        else:
            job = jobs[parts[-1]]
        route.fulfill(json=job)
    else:
        route.abort()


finish("3")
with (
    sync_playwright() as pw,
    tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
):
    ctx = pw.chromium.launch_persistent_context(
        tmp,
        channel="chromium",
        headless=True,
        executable_path=os.getenv("CHROMIUM_PATH"),
        viewport={"width": 1200, "height": 1200},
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
    ctx.route("http://127.0.0.1:8000/**", respond)
    page = ctx.new_page()
    page.goto(worker.url.rsplit("/", 1)[0] + "/library.html")
    page.locator("#insights").wait_for()

    def capture(n, caption):
        page.evaluate(
            "data=>chrome.storage.local.set(data)",
            {"job:" + k: v for k, v in jobs.items()},
        )
        page.evaluate("load()")
        page.evaluate("refreshOverview()")
        page.evaluate(
            """text=>{
          const banner=document.getElementById('caption')||document.createElement('div');
          banner.id='caption';
          banner.style.cssText='position:fixed;bottom:0;left:0;right:0;text-align:center;padding:16px;background:#113d32;color:white;font:17px system-ui';
          banner.textContent=text+'    ·    Sample data';
          document.body.append(banner);
        }""",
            caption,
        )
        page.wait_for_timeout(320)
        page.screenshot(path=Path(tmp) / f"{n}.png")

    capture(0, "01   /   Follow progress and estimated time remaining")
    page.locator("article").nth(1).get_by_text("Prioritize").click()
    capture(1, "02   /   Move the next lecture to the front of the queue")
    sample["resources"].update(gpu=97, capacity=1)
    capture(
        2, "03   /   High GPU usage limits new starts without interrupting active work"
    )
    jobs["1"].update(stalled=True, eta_seconds=None)
    page.locator("#filter").select_option("stalled")
    capture(3, "04   /   Find tasks with no recent progress")
    jobs["1"].update(stalled=False)
    finish("1")
    sample["resources"].update(gpu=23, capacity=2)
    sample.update(completed=25, samples=22)
    page.locator("#filter").select_option("ready")
    page.evaluate("data=>chrome.storage.local.set(data)", {"job:1": jobs["1"]})
    page.evaluate("load()")
    page.locator("article input").first.check()
    capture(4, "05   /   Select finished notes for study or export")
    ctx.close()
    Path("docs/library.png").write_bytes((Path(tmp) / "0.png").read_bytes())
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            "1/3",
            "-i",
            str(Path(tmp) / "%d.png"),
            "-vf",
            "fps=24,format=yuv420p",
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
            "docs/library.mp4",
        ],
        check=True,
    )
