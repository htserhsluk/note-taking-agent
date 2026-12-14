"""Only loaded in the separate Compose test project."""

import os
import socket
import subprocess
import time
from pathlib import Path

from redis import Redis

from notes import media, notion, remote
from notes.store import Retry
from notes.worker import celery

db = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


def metadata(j, **kw):
    if j.video_id.startswith("hold"):
        db.set("waiting:" + j.id, 1, ex=90)
        db.blpop("release:" + j.id, timeout=45)
    if j.video_id.startswith("private"):
        raise Retry("VIDEO_UNAVAILABLE")
    return {
        "title": "Fixture",
        "duration": 1201 if j.video_id.startswith("long") else 1200,
        "subtitles": {"en": [{"ext": "json3", "url": "fixture"}]},
    }


def captions(*args, **kwargs):
    class Data:
        def json(self):
            return {"events": [{"tStartMs": 0, "segs": [{"utf8": "Slide one"}]}]}

    return Data()


def ask(part):
    remote.pace("llm")
    db.rpush("requests", time.time())
    if db.set("limited", 1, nx=True):
        raise Retry("LLM_RATE_LIMIT", 1)
    return {
        "heading": "Lecture",
        "bullets": ["A diagram"],
        "frames": [{"timestamp_sec": 1, "caption": "Diagram explains the topic."}],
    }


def download(j, d):
    if j.video_id.startswith("broken"):
        raise Retry("VIDEO_UNAVAILABLE")
    if j.video_id.startswith("kill") and db.set(
        "locked:" + j.id, socket.gethostname(), nx=True
    ):
        time.sleep(90)
    path = Path(d) / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=duration=2:size=320x180:rate=10",
            "-c:v",
            "mpeg4",
            str(path),
        ],
        check=True,
    )
    return path


def api(token, method, path, **kwargs):
    remote.pace("notion")
    if path == "pages":
        kwargs["before_send"]()
        body = kwargs["json"]
        key = body["children"][0]["paragraph"]["rich_text"][-1]["text"][
            "content"
        ].split()[-1]
        db.incr("posted:" + key)
        if token == "uncertain":
            db.set("lost", key)
            db.set("parent:" + key, body["parent"]["page_id"])
            raise Retry("NOTION_NETWORK")
        return {"url": "https://notion.so/" + key}
    if path == "search":
        key = db.get("lost")
        return {
            "results": [
                {
                    "id": key,
                    "url": "https://notion.so/" + key,
                    "parent": {"page_id": db.get("parent:" + key)},
                }
            ]
        }
    if path.startswith("blocks/"):
        return {"results": [notion.block("paragraph", " · " + path.split("/")[1])]}
    return {"id": "fixture"}


media.fetch = metadata
media.request = captions
media.ask = ask
media.download = download
notion.api = api
__all__ = ["celery"]
