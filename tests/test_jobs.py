import pytest
from fastapi.testclient import TestClient

from notes import worker
from notes.api import app
from notes.store import Base, Fatal, Job, Retry, Session, engine

client = TestClient(app)
data = {
    "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "notion_token": "super-secret",
}


@pytest.fixture(autouse=True)
def clean():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


def submit():
    response = client.post("/jobs", json=data)
    assert response.status_code == 202
    assert response.json()["status"] == "QUEUED"
    assert response.headers["location"] == "/jobs/" + response.json()["job_id"]
    return response.json()["job_id"]


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://youtube.com.evil/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/short",
        "file:///123",
        "https://user@youtube.com/watch?v=dQw4w9WgXcQ",
    ],
)
def test_bad_url(url):
    r = client.post("/jobs", json=dict(data, youtube_url=url))
    assert r.status_code == 400 and r.json()["error"]["code"]


def test_contract():
    key = submit()
    path = "/jobs/" + key
    assert client.get(path).json() == client.get(path).json()
    assert client.get(path + "/results").status_code == 409
    assert client.get("/jobs/missing").status_code == 404
    assert client.post("/jobs", json={}).status_code == 400
    with Session() as s:
        j = s.get(Job, key)
        assert "super-secret" not in j.token
        assert j.due is not None
    assert "secret" not in client.get(path).text


def test_order_and_redelivery(monkeypatch):
    key = submit()
    calls = []

    def stage(j, s):
        calls.append(j.status)
        if j.status == "PUBLISHING":
            j.result = {
                "notion_page_url": "https://notion.so/result",
                "frames_requested": 1,
                "frames_published": 0,
            }
            j.warnings = [{"code": "FRAME_EXTRACTION_FAILED", "timestamp_sec": 3}]

    monkeypatch.setattr(worker, "perform", stage)
    for gen in range(5):
        worker.run(key, gen)
        worker.run(key, gen)
    assert calls == ["TRANSCRIBING", "SUMMARIZING", "EXTRACTING_FRAMES", "PUBLISHING"]
    r = client.get("/jobs/" + key + "/results").json()
    assert r["status"] == "COMPLETED_WITH_WARNINGS"
    assert r["result"]["frames_published"] == 0


@pytest.mark.parametrize(
    "error,expected",
    [(Retry("RATE_LIMIT", 2), "DEAD_LETTERED"), (Fatal("LIVE_VIDEO"), "FAILED")],
)
def test_retry(monkeypatch, error, expected):
    key = submit()

    def fail(*args):
        raise error

    monkeypatch.setattr(worker, "perform", fail)
    for gen in range(4):
        worker.run(key, gen)
        if gen == 1 and isinstance(error, Retry):
            r = client.get("/jobs/" + key).json()
            assert r["retry_at"] and not r["error"]
    with Session() as s:
        j = s.get(Job, key)
        assert j.status == expected and not j.token
        assert (j.due is not None) == (expected == "DEAD_LETTERED")


def test_reuse_is_scoped_and_regenerable():
    key = submit()

    def post(**extra):
        return client.post("/jobs", json={**data, **extra}).json()

    assert post()["job_id"] == key
    assert post(notion_token="another")["job_id"] != key
    assert (
        post(notion_parent_id="ecc24435-bf69-4652-9965-33ce79e12e93")["job_id"] != key
    )
    with Session.begin() as s:
        j = s.get(Job, key)
        j.status = "COMPLETED"
        j.duration_sec = 3600
        j.result = {"notion_page_url": "https://notion.so/note"}
    cached = post()
    assert cached["duration_sec"] == 3600
    assert cached["job_id"] == key and cached["reused"] and cached["result"]
    fresh = post(regenerate=True)
    assert fresh["job_id"] != key
    assert post()["job_id"] == fresh["job_id"]
    with Session.begin() as s:
        s.get(Job, fresh["job_id"]).status = "FAILED"
    assert post()["job_id"] == key


def test_failed_jobs_do_not_block_retries():
    key = submit()
    with Session.begin() as s:
        s.get(Job, key).status = "FAILED"
    assert submit() != key


def batch():
    return client.post(
        "/jobs/batch",
        json={
            "notion_token": "secret",
            "videos": ["abcdefghijk", "ZYXWVUTSRQP", "abcdefghijk"],
        },
    )


def control(job, action):
    return client.post(
        "/jobs/" + job["job_id"] + "/control",
        json={"action": action, "control_key": job["control_key"]},
    )


def test_batch_and_controls(monkeypatch):
    assert (
        client.post(
            "/jobs/batch",
            json={"notion_token": "secret", "videos": ["abcdefghijk", "bad"]},
        ).status_code
        == 400
    )
    assert batch().status_code == 202
    a, b = batch().json()["jobs"]
    assert a["reused"] and b["reused"] and a["video_id"] == "abcdefghijk"
    assert control({**a, "control_key": b["control_key"]}, "cancel").status_code == 403
    assert control(a, "pause").json()["paused"]
    worker.run(a["job_id"], 0)
    assert control(a, "resume").json()["status"] == "QUEUED"
    assert control(a, "prioritize").json()["priority"] == 1
    sent = []
    monkeypatch.setattr(
        worker.stage, "apply_async", lambda args, queue: sent.append(args)
    )
    assert worker.dispatch() and sent == [[a["job_id"], 2]]
    assert control(a, "cancel").json()["status"] == "CANCELLED"
    worker.run(*sent[0])
    with Session() as s:
        j = s.get(Job, a["job_id"])
        assert not j.token and not j.payload and j.finished and j.due is None
    assert batch().json()["jobs"][0]["job_id"] != a["job_id"]
    assert "control_key" not in client.get("/jobs/" + a["job_id"]).json()


def test_publish_is_locked():
    key = client.post("/jobs", json=data).json()
    with Session.begin() as s:
        s.get(Job, key["job_id"]).status = "PUBLISHING"
    for action in ["cancel", "pause", "prioritize"]:
        assert control(key, action).status_code == 409


@pytest.mark.parametrize(
    ("failure", "code"),
    [(Retry("NETWORK"), "NETWORK"), (ValueError("bad response"), "PROCESSING_ERROR")],
)
def test_checkpoint_recovery(monkeypatch, failure, code):
    job = client.post("/jobs", json={**data, "recover": True}).json()
    key = job["job_id"]
    worker.run(key, 0)

    def fail(j, s):
        j.duration_sec = 600
        j.checkpoint(s, audio_offset=300, audio_cues=[[0, "hello"]])
        raise failure

    monkeypatch.setattr(worker, "perform", fail)
    for i in range(1, 4):
        worker.run(key, i)
    out = client.get("/jobs/" + key).json()
    assert out["paused"] and out["recovery"] == code and 10 < out["progress"] < 35
    assert not control(job, "resume").json()["paused"]
    with Session() as s:
        j = s.get(Job, key)
        assert j.payload["audio_offset"] == 300 and j.attempts == 0 and j.due


def test_stale_commit_after_cancel():
    from sqlalchemy.orm.exc import StaleDataError

    job = client.post("/jobs", json=data).json()
    with Session() as s:
        stale = s.get(Job, job["job_id"])
        assert control(job, "cancel").is_success
        with pytest.raises(StaleDataError):
            stale.checkpoint(s, sections=["must not return"])


def test_poll_does_not_read_checkpoint_blobs():
    from sqlalchemy import event

    key = submit()
    with Session() as s:
        j = s.get(Job, key)
        j.status = "TRANSCRIBING"
        j.duration_sec = 900
        j.checkpoint(s, audio_offset=300)
    statements = []

    def capture(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        status = client.get("/jobs/" + key).json()
        assert 10 < status["progress"] < 35
        assert all(
            "jobs.payload" not in sql and "jobs.token" not in sql for sql in statements
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture)


def test_active_job_can_opt_into_recovery():
    key = submit()
    assert client.post("/jobs", json={**data, "recover": True}).json()["job_id"] == key
    assert submit() == key
    with Session() as s:
        assert s.get(Job, key).recover


def test_recovery_respects_provider_deadline(monkeypatch):
    import time

    job = client.post("/jobs", json={**data, "recover": True}).json()
    key = job["job_id"]
    with Session.begin() as s:
        j = s.get(Job, key)
        j.status = "SUMMARIZING"
        j.payload = {"cues": [[0, "topic"]]}
        j.attempts = worker.limit - 1

    def limited(*a):
        raise Retry("LLM_RATE_LIMIT", 3600)

    monkeypatch.setattr(worker, "perform", limited)
    earliest = time.time() + 3600
    worker.run(key, 0)
    assert control(job, "resume").json()["retry_at"] >= earliest
    with Session() as s:
        assert s.get(Job, key).due >= earliest
    assert not worker.dispatch()
