import base64
import hashlib
from urllib.parse import urlsplit

from .remote import request
from .store import Fatal, Retry, cipher


def api(token, method, path, **kwargs):
    return request(
        "notion",
        method,
        "https://api.notion.com/v1/" + path,
        headers={"Authorization": "Bearer " + token, "Notion-Version": "2025-09-03"},
        **kwargs,
    ).json()


def destination(token, parent):
    try:
        api(token, "GET", "pages/" + parent)
        return {"page_id": parent}, "title"
    except Fatal as exc:
        if str(exc) not in {"NOTION_404", "NOTION_400"}:
            raise
    db = api(token, "GET", "databases/" + parent)
    source = db["data_sources"][0]["id"]
    schema = api(token, "GET", "data_sources/" + source)
    key = next(k for k, v in schema["properties"].items() if v["type"] == "title")
    return {"data_source_id": source}, key


def reference(key):
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def find_page(token, j):
    # Older pending writes included the job ID in their title.
    marker = j.payload.get("reference")
    query = j.video_title[:300] if marker else j.id
    params = {
        "query": query,
        "filter": {"property": "object", "value": "page"},
        "sort": {"direction": "descending", "timestamp": "last_edited_time"},
    }
    for _ in range(3):
        response = api(token, "POST", "search", json=params)
        for page in response["results"]:
            if not marker:
                for prop in page["properties"].values():
                    if any(j.id in t["plain_text"] for t in prop.get("title", [])):
                        return page["url"]
                continue
            parent = page.get("parent", {})
            if j.parent.replace("-", "") not in [
                str(v).replace("-", "") for v in parent.values()
            ]:
                continue
            data = api(token, "GET", "blocks/" + page["id"] + "/children?page_size=1")
            for block_data in data["results"]:
                for part in block_data.get("paragraph", {}).get("rich_text", []):
                    if part.get("text", {}).get("content") == " · " + marker:
                        return page["url"]
        if not response.get("has_more"):
            break
        params["start_cursor"] = response["next_cursor"]


def rich(text):
    return [
        {"type": "text", "text": {"content": text[i : i + 1800]}}
        for i in range(0, len(text), 1800)
    ]


def block(kind, text):
    return {"object": "block", "type": kind, kind: {"rich_text": rich(text)}}


def upload(token, frame):
    info = api(
        token,
        "POST",
        "file_uploads",
        json={
            "mode": "single_part",
            "filename": "frame.jpg",
            "content_type": "image/jpeg",
        },
    )
    file = api(
        token,
        "POST",
        "file_uploads/" + info["id"] + "/send",
        files={"file": ("frame.jpg", base64.b64decode(frame["jpeg"]), "image/jpeg")},
    )
    minutes, seconds = divmod(round(frame["timestamp_sec"], 6), 60)
    clock = f"{int(minutes)}:{seconds:09.6f}".rstrip("0").rstrip(".")
    return {
        "object": "block",
        "type": "image",
        "image": {
            "type": "file_upload",
            "file_upload": {"id": file["id"]},
            "caption": rich(f"{clock} · " + frame["caption"]),
        },
    }


def study_blocks(sections, frame_count):
    blocks = []
    for section in sections:
        blocks.append(block("heading_2", section["heading"]))
        blocks.extend(block("bulleted_list_item", b) for b in section["bullets"])
    if len(blocks) + frame_count <= 99:
        return blocks
    # Pack long outlines into paragraphs, reserving space for all selected visuals.
    combined = "\n\n".join(
        section["heading"] + "\n" + "\n".join("• " + b for b in section["bullets"])
        for section in sections
    )
    parts = rich(combined)
    return [
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": parts[i : i + 80]},
        }
        for i in range(0, len(parts), 80)
    ]


def publish(j, s):
    token = cipher.decrypt(j.token.encode()).decode()
    p = j.payload
    if p.get("creating"):
        # A previous POST might have succeeded. Never blindly repeat it.
        url = find_page(token, j)
        if not url:
            raise Retry("CHECK_NOTION_BEFORE_REPLAY", 5)
        count = p["published"]
    else:
        parent, key = destination(token, j.parent)
        marker = reference(j.id)
        source = block("paragraph", "Watch on YouTube")
        line = source["paragraph"]["rich_text"]
        line[0]["text"]["link"] = {
            "url": "https://www.youtube.com/watch?v=" + j.video_id
        }
        line.extend(rich(" · " + marker))
        blocks = [source, *study_blocks(p["sections"], len(p["frames"]))]
        count = 0
        for frame in p["frames"]:
            if len(blocks) >= 100:
                j.warn("PAGE_BLOCK_LIMIT", frame["timestamp_sec"])
                continue
            try:
                image = upload(token, frame)
                image["image"]["caption"][0]["text"]["link"] = {
                    "url": line[0]["text"]["link"]["url"]
                    + "&t="
                    + str(int(frame["timestamp_sec"]))
                    + "s"
                }
                blocks.append(image)
            except Fatal as exc:
                if str(exc) not in {"NOTION_400", "NOTION_413"}:
                    raise
                j.warn("FRAME_UPLOAD_FAILED", frame["timestamp_sec"])
                continue
            count += 1
            j.units, j.total = count, len(p["frames"])
            j.checkpoint(s)
        title = j.video_title[:300]
        body = {
            "parent": parent,
            "properties": {key: {"title": rich(title)}},
            "children": blocks,
        }

        def mark_intent():
            j.checkpoint(s, creating=True, published=count, reference=marker)

        try:
            url = api(token, "POST", "pages", json=body, before_send=mark_intent)["url"]
        except Retry as exc:
            if str(exc) in {"NOTION_RATE_LIMIT", "NOTION_NOT_SENT"}:
                j.checkpoint(s, creating=False)
            raise
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise Retry("INVALID_PAGE_URL")
    j.result = {
        "notion_page_url": url,
        "frames_requested": p["requested"],
        "frames_published": count,
    }
