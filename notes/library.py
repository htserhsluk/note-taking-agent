"""Playlist previews and on-demand exports for the local Chrome library."""

import io
import re
import zipfile
from urllib.parse import urlsplit

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from yt_dlp.utils import DownloadError

from . import media, notion
from .store import Fatal, Job, Retry, Session

router = APIRouter()


def failure(code, message, status):
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status
    )


@router.get("/playlist")
def playlist(
    key: str = Query(pattern=r"^[a-zA-Z0-9_-]{10,100}$"),
    start: int = Query(1, ge=1, le=10000),
):
    videos = {}
    try:
        with media.YouTube(
            {
                "logger": media.Log(),
                "extract_flat": True,
                "playliststart": start,
                "playlistend": start + 49,
                "socket_timeout": 15,
                "retries": 0,
            }
        ) as yt:
            info = yt.extract_info(
                "https://www.youtube.com/playlist?list=" + key, download=False
            )
            entries = list(info.get("entries") or [])
            for entry in entries:
                vid = (entry or {}).get("id")
                if isinstance(vid, str) and re.fullmatch(r"[a-zA-Z0-9_-]{11}", vid):
                    videos.setdefault(vid, entry.get("title") or vid)
    except (DownloadError, Retry):
        return failure(
            "PLAYLIST_UNAVAILABLE",
            "Check that the playlist is public and try again.",
            503,
        )
    return {
        "videos": [{"id": k, "title": v} for k, v in videos.items()],
        "more": len(entries) >= 50,
    }


class Export(BaseModel):
    notion_token: str = Field(pattern=r"^[!-~]{1,4096}$")
    jobs: list[str] = Field(min_length=1, max_length=20)
    archive: bool = False


def page_id(url):
    match = re.search(
        r"([a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})$",
        urlsplit(url).path.rstrip("/"),
    )
    if not match:
        raise Fatal("BAD_PAGE")
    return match[1]


def blocks(token, url):
    key = page_id(url)
    params = {"page_size": 100}
    while True:
        data = notion.api(token, "GET", "blocks/" + key + "/children", params=params)
        for b in data["results"]:
            kind = b["type"]
            obj = b[kind]
            parts = obj.get("caption" if kind == "image" else "rich_text", [])
            content = "".join(t["plain_text"] for t in parts)
            if not content or content.startswith("Watch on YouTube · "):
                continue
            yield kind, content
        if not data.get("has_more"):
            break
        params["start_cursor"] = data["next_cursor"]


def markdown(token, title, vid, url):
    lines = ["# " + title, "https://www.youtube.com/watch?v=" + vid, url]
    for kind, content in blocks(token, url):
        prefix = {"heading_2": "## ", "bulleted_list_item": "- ", "image": "> "}.get(
            kind, ""
        )
        lines.append(prefix + content)
    return "\n\n".join(lines) + "\n"


@router.post("/export")
def export(body: Export):
    pages = []
    with Session() as s:
        for key in body.jobs:
            job = s.get(Job, key)
            if not job or not job.result:
                return failure("UNAVAILABLE", "A selected note is unavailable.", 404)
            pages.append(
                (
                    job.video_title or job.video_id,
                    job.video_id,
                    job.result["notion_page_url"],
                )
            )
    try:
        notes = [markdown(body.notion_token, *page) for page in pages]
    except Fatal:
        return failure("ACCESS", "Check your Notion connection and page access.", 403)
    except Retry:
        return failure("BUSY", "Notion is busy. Retry shortly.", 503)
    headers = {"Cache-Control": "no-store"}
    if not body.archive:
        return JSONResponse({"notes": notes}, headers=headers)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for i, note in enumerate(notes):
            archive.writestr(f"{i + 1:02d}-{pages[i][1]}.md", note)
    return Response(buffer.getvalue(), media_type="application/zip", headers=headers)
