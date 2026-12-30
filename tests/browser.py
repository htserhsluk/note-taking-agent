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

    batch_state = {"status": "QUEUED"}

    def gateway(route):
        if route.request.url.endswith("/insights"):
            route.fulfill(
                json={
                    "completed": 12,
                    "failed": 1,
                    "speed": 3.5,
                    "median_seconds": 125,
                    "samples": 12,
                    "resources": {
                        "cpu": 34,
                        "memory": 55,
                        "gpu": None,
                        "vram": None,
                        "capacity": 2,
                        "slots": 2,
                    },
                }
            )
            return
        if route.request.url.endswith("/jobs/stale"):
            route.fulfill(
                status=404,
                content_type="application/json",
                body='{"error":{"message":"Missing"}}',
            )
            return
        if "/study/" in route.request.url:
            action = route.request.url.split("/")[-1]
            data = route.request.post_data_json
            assert len(data["scope"]) == 64
            if action == "index":
                assert data["retention_days"] == 7
            if action == "ask" and data["query"] == "Why?":
                assert data["history"] == ["What is preserved?"]
            if action != "clear":
                assert data["notion_token"] == "test"
            result = {
                "count": 3,
                "answer": "Length is preserved.",
                "sources": [
                    {
                        "text": line,
                        "title": "Vectors",
                        "page": "https://notion.so/test",
                        "video": "abcdefghijk",
                        "job": "2",
                        "seconds": 65,
                    }
                    for line in [
                        "Rotation preserves length.",
                        "Matrices transform coordinates.",
                        "Determinants measure area.",
                    ]
                ],
            }
        elif "/playlist?" in route.request.url:
            result = {"videos": [{"id": "ZYXWVUTSRQP", "title": "Lesson three"}]}
        elif route.request.method == "POST" and route.request.url.endswith(
            "/jobs/batch"
        ):
            videos = route.request.post_data_json["videos"]
            assert videos == ["ZYXWVUTSRQP"]
            calls.extend(videos)
            result = {
                "jobs": [
                    {
                        "job_id": "batch",
                        "control_key": "cap",
                        "video_id": videos[0],
                        "status": "QUEUED",
                    }
                ]
            }
        elif route.request.url.endswith("/jobs/batch/control"):
            command = route.request.post_data_json
            assert command["control_key"] == "cap"
            result = {
                "paused": command["action"] == "pause",
                "status": "QUEUED",
                "progress": 0,
            }
            batch_state.update(result)
        elif route.request.url.endswith("/jobs/batch") and batch_state:
            result = batch_state
        elif route.request.url.endswith("/export"):
            result = {"notes": ["# Graphs"]}
        elif route.request.method == "POST":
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
    power = popup.get_by_role("switch", name="Frameleaf")
    popup.locator("#power[aria-checked=true]").wait_for(timeout=3000)
    assert power.get_attribute("aria-checked") == "true"
    take = page.get_by_text("Take Notes")
    take.wait_for(timeout=4000)
    open_library = ctx.new_page()
    open_library.goto(origin + "/library.html")
    open_library.locator("#insights").wait_for()
    power.click()
    take.wait_for(state="detached", timeout=3000)
    open_library.locator("#offMessage").wait_for(timeout=3000)
    popup.reload()
    popup.locator("#power[aria-checked=false]").wait_for(timeout=3000)
    assert not popup.locator("main").is_visible()
    other = ctx.new_page()
    other.goto(page.url)
    assert (
        "off"
        in (
            open_library.evaluate(
                """async()=> (await chrome.runtime.sendMessage({type:"batch",videos:["abcdefghijk"]})).error"""
            )
        ).lower()
    )
    assert not calls and other.get_by_text("Take Notes").count() == 0
    power.press("Space")
    take.wait_for(timeout=3000)
    other.get_by_text("Take Notes").wait_for(timeout=3000)
    open_library.locator("main").wait_for(timeout=3000)
    assert take.count() == 1
    other.close()
    open_library.close()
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
    first = popup.locator("article a").first
    first.focus()
    popup.evaluate("render()")
    assert first.evaluate("link => link === document.activeElement"), (
        "polling stole focus"
    )
    assert popup.locator("#library").count() == 1
    dashboard = ctx.new_page()
    dashboard.goto(origin + "/library.html")
    dashboard.locator("#speed").get_by_text("3.5×").wait_for(timeout=5000)
    assert not dashboard.locator("#alerts").is_checked()
    assert "34%" in dashboard.locator("#resources").inner_text()
    dashboard.locator("#jobs article").nth(1).wait_for(timeout=5000)
    dashboard.locator("#search").fill("abcdefghijk")
    assert dashboard.locator("#jobs article").count() == 1
    dashboard.locator("#jobs input").first.check()
    dashboard.locator("#study").click(timeout=2500)
    assert dashboard.locator("#retention").input_value() == "0"
    dashboard.locator("#retention").select_option("7")
    dashboard.locator("#indexNotes").click()
    dashboard.get_by_text("3 passages indexed", exact=False).wait_for(timeout=3000)
    dashboard.locator("#question").fill("What is preserved?")
    dashboard.locator("#ask").click()
    dashboard.get_by_text("Length is preserved.", exact=True).wait_for(timeout=3000)
    assert (
        dashboard.locator("#results a").first.get_attribute("href").endswith("&t=65s")
    )
    dashboard.locator("#question").fill("Why?")
    dashboard.locator("#ask").click()
    dashboard.locator("#results h3").nth(1).wait_for(timeout=3000)
    dashboard.locator("#resetChat").click()
    assert dashboard.locator("#results").inner_text() == ""
    dashboard.locator("#question").fill("What is preserved?")
    if os.getenv("CAPTURE_STUDY"):
        dashboard.set_viewport_size({"width": 1080, "height": 1000})
        dashboard.screenshot(path=".local/study.png", full_page=True)
    dashboard.evaluate("""() => {
        const send=window.fetch;
        window.fetch=(...args)=>new Promise(resolve=>{
            document.body.dataset.pending="true";window.finishAsk=()=>{window.fetch=send;resolve(send(...args));};
        });
    }""")
    dashboard.locator("#ask").click()
    dashboard.locator("body[data-pending]").wait_for(timeout=3000)
    dashboard.evaluate("chrome.storage.local.remove('auth')")
    dashboard.get_by_text("Disconnected from Notion.").wait_for(timeout=3000)
    dashboard.evaluate("window.finishAsk()")
    dashboard.evaluate(
        "new Promise(resolve=>{const id=setInterval(()=>{if(!busy){clearInterval(id);resolve();}},20);})"
    )
    assert dashboard.locator("#results").inner_text() == ""
    dashboard.evaluate("chrome.storage.local.set({auth:{access_token:'test'}})")
    dashboard.locator("#cards").click()
    dashboard.get_by_text("Reveal answer").click(timeout=3000)
    dashboard.get_by_text("Got it", exact=True).click()
    dashboard.locator("#quiz").click()
    dashboard.get_by_text("Using a fill-in-the-blank quiz", exact=False).wait_for(
        timeout=3000
    )
    dashboard.locator("#results .option").first.click(timeout=3000)
    dashboard.get_by_text("Next question").wait_for(timeout=3000)
    dashboard.on("dialog", lambda dialog: dialog.accept())
    dashboard.locator("#forget").click()
    dashboard.get_by_text("Study data cleared.", exact=True).wait_for(timeout=3000)
    dashboard.locator("#study").click()
    with dashboard.expect_download(timeout=5000) as export:
        dashboard.locator("#markdown").click()
    assert export.value.path().read_text() == "# Graphs"
    dashboard.locator("#playlist").fill(
        "https://www.youtube.com/playlist?list=PLabcdefghijk"
    )
    dashboard.locator("#preview").click()
    dashboard.get_by_text("Lesson three").wait_for(timeout=5000)
    dashboard.locator("#queue").click()
    dashboard.get_by_text("1 video queued").wait_for(timeout=5000)
    assert calls[-1].endswith("ZYXWVUTSRQP")
    dashboard.locator("#search").fill("ZYXWVUTSRQP")
    dashboard.get_by_role("button", name="Pause", exact=True).click(timeout=3000)
    dashboard.get_by_role("button", name="Resume", exact=True).click(timeout=3000)
    dashboard.get_by_role("button", name="Pause", exact=True).wait_for(timeout=3000)
    dashboard.locator("#search").fill("")
    batch_state.clear()
    if os.getenv("CAPTURE_LIBRARY"):
        dashboard.locator("#search").fill("")
        dashboard.screenshot(path=".local/library.png")
    dashboard.evaluate("""chrome.storage.local.set(Object.fromEntries(
        ['stale','four','five','six','seven','eight'].map((key,i)=>['job:'+key,
        {job_id:key,video_id:key,status:'QUEUED',created:Date.now()+100-i}])))""")
    popup.close()
    dashboard.evaluate("poll()")
    assert dashboard.evaluate(
        "async()=>!!(await chrome.storage.local.get('job:eight'))['job:eight'].result"
    )
    dashboard.evaluate(
        "chrome.storage.local.remove(['stale','four','five','six','seven','eight'].map(k=>'job:'+k))"
    )
    dashboard.close()
    popup = ctx.new_page()
    popup.goto(origin + "/popup.html")
    popup.locator("article").nth(2).wait_for(timeout=6000)
    popup.locator("article a").nth(2).wait_for(timeout=6000)
    popup.locator("#clear").click()
    popup.locator("article").first.wait_for(state="detached")
    popup.add_init_script("window.setTimeout=()=>0")
    popup.reload()
    popup.evaluate("""chrome.storage.local.set({'job:3':{job_id:'3',video_id:'abcdefghijk',
        video_title:'Matrices and transformations', status:'SUMMARIZING', progress:35}})""")
    popup.evaluate("render()")
    assert "35%" in popup.locator("article").inner_text()
    assert (
        popup.locator("article progress").get_attribute("aria-valuetext")
        == "Summarizing"
    )
    if os.getenv("CAPTURE_DEMO"):
        out = extension.parent / "docs" / "demo"
        out.mkdir(exist_ok=True)
        popup.set_viewport_size({"width": 370, "height": 520})
        popup.evaluate("chrome.storage.local.clear()")
        popup.evaluate("render()")
        popup.screenshot(path=out / "0.png")
        for number, (status, progress) in enumerate(
            zip(
                [
                    "QUEUED",
                    "TRANSCRIBING",
                    "SUMMARIZING",
                    "EXTRACTING_FRAMES",
                    "PUBLISHING",
                    "COMPLETED",
                ],
                [0, 10, 35, 68, 88, 100],
            ),
            1,
        ):
            current = {
                "job_id": "1",
                "created": 2,
                "video_title": "Linear transformations and matrices",
                "status": status,
                "progress": progress,
                "warnings": [],
            }
            if status == "COMPLETED":
                current["result"] = {
                    "frames_requested": 8,
                    "frames_published": 8,
                    "notion_page_url": "https://notion.so/test",
                }
            previous = {
                "job_id": "2",
                "created": 1,
                "video_title": "The geometry of dot products",
                "status": "COMPLETED",
                "warnings": [],
                "result": {
                    "frames_requested": 3,
                    "frames_published": 3,
                    "notion_page_url": "https://notion.so/test",
                },
            }
            popup.evaluate(
                "data=>chrome.storage.local.set(data)",
                {"auth": {"access_token": "test"}, "job:1": current, "job:2": previous},
            )
            popup.evaluate("render()")
            popup.screenshot(path=out / f"{number}.png")
    ctx.close()
    print("Chromium extension smoke test passed")
