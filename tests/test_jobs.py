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
    [(Retry("RATE_LIMIT", 2), "DEAD_LETTERED"), (Fatal("TOO_LONG"), "FAILED")],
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
