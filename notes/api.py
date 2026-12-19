import asyncio
import hmac
import os
import re
import time
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from prometheus_client import CollectorRegistry, Gauge, generate_latest
from pydantic import BaseModel, Field
from redis import Redis
from sqlalchemy import func, select, text
from sqlalchemy.orm import defer

from . import insights, study
from .library import router
from .store import STAGES, Job, Session, cipher
from .study import router as study_router
from .worker import celery


def purge():
    with study.database():
        pass


async def sweep():
    while True:
        with suppress(psycopg.Error):
            await asyncio.to_thread(purge)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app):
    if not os.getenv("STUDY_DB"):
        yield
        return
    task = asyncio.create_task(sweep())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Video Notes", lifespan=lifespan)
app.include_router(router)
app.include_router(study_router)


def error(code, message, status=400):
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status
    )


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc):
    return error(
        "INVALID_REQUEST", "Check the YouTube URL, Notion token and destination."
    )


class Options(BaseModel):
    recover: bool = False
    notion_token: str = Field(min_length=1, max_length=4096)
    notion_parent_id: UUID | None = None
    regenerate: bool = False
    style: Literal["concise", "detailed", "revision", "interview"] = "concise"


class Submission(Options):
    youtube_url: str = Field(max_length=2048)


class Batch(Options):
    videos: list[
        Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{11}$", max_length=11)]
    ] = Field(min_length=1, max_length=50)


class Control(BaseModel):
    control_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["pause", "resume", "cancel", "prioritize", "normal"]


def video_id(url):
    u = urlsplit(url)
    if u.scheme not in ("https", "http"):
        raise ValueError
    if u.netloc.lower() == "youtu.be":
        key = u.path[1:]
    elif (
        u.netloc.lower() in {"www.youtube.com", "youtube.com", "m.youtube.com"}
        and u.path == "/watch"
    ):
        key = parse_qs(u.query).get("v", [""])[0]
    else:
        raise ValueError
    if not re.fullmatch("[A-Za-z0-9_-]{11}", key):
        raise ValueError
    return key


@app.post("/jobs", status_code=202)
def submit(body: Submission, response: Response):
    try:
        vid = video_id(body.youtube_url)
    except ValueError:
        return error("INVALID_URL", "Use a YouTube watch or share link.")
    response.headers["Cache-Control"] = "no-store"
    result = enqueue(body, [vid])
    if not isinstance(result, list):
        return result
    response.headers["Location"] = "/jobs/" + result[0]["job_id"]
    return result[0]


def sign(value):
    return hmac.digest(os.environ["TOKEN_KEY"].encode(), value.encode(), "sha256").hex()


def details(j):
    return {
        "job_id": j.id,
        "video_id": j.video_id,
        "status": j.status,
        "paused": j.paused,
        "priority": j.priority,
        "recovery": j.recovery,
        "progress": j.progress,
        "units": j.units,
        "total": j.total,
        "video_title": j.video_title,
        "duration_sec": j.duration_sec,
        "retry_at": j.retry_at,
        "result": j.result,
        "warnings": j.warnings,
        "error": j.error,
    }


def enqueue(body, videos):
    if not re.fullmatch(r"[!-~]+", body.notion_token):
        return error("INVALID_TOKEN", "Reconnect Notion.")
    try:
        parent = body.notion_parent_id or UUID(os.getenv("NOTION_PARENT_ID", ""))
    except ValueError:
        return error(
            "NO_PARENT", "Configure a default Notion page or provide a destination."
        )
    prefix = "" if body.style == "concise" else body.style + ":"
    fingerprints = {
        vid: sign(f"{prefix}{vid}:{parent}:{body.notion_token}") for vid in videos
    }
    jobs = []
    with Session.begin() as s:
        # Lock overlapping playlists in a consistent order, then insert in user order.
        if s.get_bind().dialect.name == "postgresql":
            for fingerprint in sorted(fingerprints.values()):
                s.execute(
                    text("select pg_advisory_xact_lock(hashtextextended(:key,1))"),
                    {"key": fingerprint},
                )
        for vid, fingerprint in fingerprints.items():
            j = s.scalar(
                select(Job)
                .where(
                    Job.reuse_key == fingerprint,
                    Job.status.not_in(["CANCELLED", "FAILED", "DEAD_LETTERED"]),
                )
                .with_for_update()
                .order_by(Job.created.desc())
                .limit(1)
            )
            reused = bool(
                j and (j.status in STAGES or (j.result and not body.regenerate))
            )
            if reused and j.status in STAGES and body.recover:
                j.recover = True
            if not reused:
                j = Job(
                    id=str(uuid4()),
                    reuse_key=fingerprint,
                    recover=body.recover,
                    payload={"style": body.style},
                    video_id=vid,
                    parent=str(parent),
                    token=cipher.encrypt(body.notion_token.encode()).decode(),
                )
                s.add(j)
                s.flush()
            jobs.append(
                {**details(j), "reused": reused, "control_key": sign("control:" + j.id)}
            )
    return jobs


@app.post("/jobs/batch", status_code=202)
def batch(body: Batch, response: Response):
    response.headers["Cache-Control"] = "no-store"
    result = enqueue(body, body.videos)
    return {"jobs": result} if isinstance(result, list) else result


@app.post("/jobs/{key}/control")
def control(key: str, body: Control):
    if not hmac.compare_digest(body.control_key, sign("control:" + key)):
        return error("DENIED", "This browser cannot control that job.", 403)
    with Session.begin() as s:
        j = s.get(Job, key, with_for_update=True)
        if not j:
            return error("NOT_FOUND", "Job not found.", 404)
        if j.status not in STAGES or j.status == "PUBLISHING":
            return error(
                "LOCKED", "Publishing or finished jobs cannot be changed.", 409
            )
        if body.action in {"prioritize", "normal"}:
            j.priority = int(body.action == "prioritize")
        elif body.action == "cancel":
            j.stop_clock(checkpoint_only=True)
            j.generation += 1
            j.status = "CANCELLED"
            j.error = {"code": "CANCELLED"}
            j.finished = time.time()
            j.paused = False
            j.payload = {}
            j.token = ""
            j.due = j.retry_at = j.recovery = None
        elif body.action == "pause" and not j.paused:
            j.stop_clock(checkpoint_only=True)
            j.generation += 1
            j.paused = True
            j.due = None
        elif body.action == "resume" and j.paused:
            j.generation += 1
            j.paused = False
            if j.recovery:
                j.attempts = 0
                j.recovery = None
            j.activity = time.time()
            j.due = max(time.time(), j.retry_at or 0)
        return {**details(j), **insights.timing(j, time.time(), None)}


def lookup(key, results):
    with Session() as s:
        j = s.get(Job, key, options=[defer(Job.payload), defer(Job.token)])
        if not j:
            return error("NOT_FOUND", "Job not found.", 404)
        if results and j.status in STAGES:
            return error("IN_PROGRESS", "Still working.", 409)
        out = {
            "status": j.status,
            "warnings": j.warnings,
            "error": j.error,
            "result": j.result,
        }
        if not results:
            rate = (
                insights.history(s)[1]
                if os.getenv("FRAMELEAF_INSIGHTS") == "1"
                and j.status in STAGES
                and j.duration_sec
                and not j.paused
                else None
            )
            return {**details(j), **insights.timing(j, time.time(), rate)}
        return out


@app.get("/jobs/{key}")
def status(key: str):
    return lookup(key, False)


@app.get("/jobs/{key}/results")
def results(key: str):
    return lookup(key, True)


@app.get("/insights")
def dashboard(response: Response):
    if os.getenv("FRAMELEAF_INSIGHTS") != "1":
        return error("DISABLED", "Local monitoring is disabled.", 404)
    response.headers["Cache-Control"] = "no-store"
    with Session() as s:
        stats, _ = insights.history(s)
    return {**stats, "resources": insights.snapshot()}


@app.get("/healthz")
def health():
    try:
        with Session() as s:
            s.execute(select(Job.id).limit(1))
        Redis.from_url(
            os.environ["REDIS_URL"], socket_connect_timeout=2, socket_timeout=2
        ).ping()
        with celery.connection_for_write() as conn:
            conn.ensure_connection(max_retries=0)
    except Exception:  # noqa: BLE001 - Map all dependency failures to a safe health response.
        return error("UNAVAILABLE", "Check database, broker and Redis.", 503)
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    registry = CollectorRegistry()
    count = Gauge("notes_jobs", "Job count", ["status"], registry=registry)
    latency = Gauge(
        "notes_mean_seconds", "Mean completion time", ["status"], registry=registry
    )
    with Session() as s:
        for state, n, avg in s.execute(
            select(
                Job.status, func.count(), func.avg(Job.finished - Job.created)
            ).group_by(Job.status)
        ):
            count.labels(state).set(n)
            if avg is not None:
                latency.labels(state).set(avg)
    return Response(generate_latest(registry), media_type="text/plain")


class Exchange(BaseModel):
    code: str | None = None
    refresh_token: str | None = None


@app.get("/oauth/config")
def config():
    if not all(
        os.getenv(k)
        for k in ("NOTION_CLIENT_ID", "NOTION_REDIRECT_URI", "NOTION_CLIENT_SECRET")
    ):
        return error("SETUP", "Configure Notion OAuth on the gateway first.", 503)
    return {
        "client_id": os.environ["NOTION_CLIENT_ID"],
        "redirect_uri": os.environ["NOTION_REDIRECT_URI"],
    }


@app.post("/oauth/token")
def exchange(body: Exchange, response: Response):
    from . import remote
    from .store import Fatal, Retry

    if bool(body.code) == bool(body.refresh_token):
        return error("BAD_CODE", "Provide a code or refresh token.")
    setup = config()
    if isinstance(setup, Response):
        return setup
    if body.code:
        payload = {
            "grant_type": "authorization_code",
            "code": body.code,
            "redirect_uri": setup["redirect_uri"],
        }
    else:
        payload = {"grant_type": "refresh_token", "refresh_token": body.refresh_token}
    try:
        result = remote.request(
            "notion",
            "POST",
            "https://api.notion.com/v1/oauth/token",
            auth=(setup["client_id"], os.environ["NOTION_CLIENT_SECRET"]),
            json=payload,
        ).json()
    except Fatal:
        return error("SIGN_IN", "Disconnect and sign into Notion again.", 401)
    except Retry:
        return error("BUSY", "Notion is busy. Retry shortly.", 503)
    response.headers["Cache-Control"] = "no-store"
    return {
        k: result[k]
        for k in ("access_token", "refresh_token", "expires_in")
        if k in result
    }
