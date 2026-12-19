import time

import pytest
from fastapi.testclient import TestClient

from notes import insights, worker
from notes.api import app
from notes.store import Base, Job, Session, engine


@pytest.fixture(autouse=True)
def db(monkeypatch):
    Base.metadata.create_all(engine)
    monkeypatch.setenv("FRAMELEAF_INSIGHTS", "1")
    monkeypatch.setattr(insights, "snapshot", lambda: None)
    yield
    Base.metadata.drop_all(engine)


def job(key, **kw):
    return Job(id=key, token="private", parent="hidden", video_id="private-name", **kw)


@pytest.mark.parametrize("field", ["cpu", "memory", "gpu", "vram"])
def test_pressure(field):
    assert insights.capacity({field: 99}, 4) == 1
    assert insights.capacity({field: 20}, 4) == 4
    assert insights.capacity({field: None}, 2) == 2
    assert insights.capacity({field: 100}, 1) == 1


def test_cpu():
    assert insights.cpu_percent((100, 50), (200, 70)) == 80
    assert insights.cpu_percent(None, (200, 70)) is None
    assert insights.cpu_percent((100, 50), (100, 50)) is None


def test_eta_and_stall():
    j = job(
        "abc",
        status="SUMMARIZING",
        duration_sec=600,
        units=1,
        total=3,
        elapsed=40,
        active_since=100,
        activity=110,
    )
    slow = insights.timing(j, 120, 0.6)
    fast = insights.timing(j, 120, 0.2)
    assert slow["eta_seconds"] > fast["eta_seconds"] > 0
    assert insights.timing(j, 2000, 0.5)["stalled"]
    assert insights.timing(j, 2000, 0.5)["eta_seconds"] is None
    j.paused = True
    assert not insights.timing(j, 2000, 0.5)["stalled"]
    j.paused = False
    j.retry_at = 2500
    assert not insights.timing(j, 2000, 0.5)["stalled"]
    j.status = "CANCELLED"
    assert insights.timing(j, 3000, None)["eta_seconds"] is None


def test_analytics_private(monkeypatch):
    with Session.begin() as s:
        s.add_all(
            [
                job(
                    "a",
                    status="COMPLETED",
                    duration_sec=120,
                    elapsed=60,
                    finished=time.time(),
                ),
                job("b", status="FAILED", finished=time.time()),
                job("c", status="CANCELLED", finished=time.time()),
            ]
        )
    client = TestClient(app)
    r = client.get("/insights")
    assert r.status_code == 200 and "private" not in r.text and "hidden" not in r.text
    assert (
        r.json()["completed"] == 1
        and r.json()["failed"] == 1
        and r.json()["speed"] == 2
    )
    monkeypatch.delenv("FRAMELEAF_INSIGHTS")
    assert client.get("/insights").status_code == 404


def test_worker_time(monkeypatch):
    with Session.begin() as s:
        s.add(job("abc", status="SUMMARIZING", elapsed=7))

    def run(j, s):
        assert j.active_since and j.activity
        j.checkpoint(s, sections=["hello"])

    monkeypatch.setattr(worker, "perform", run)
    worker.run("abc", 0)
    with Session() as s:
        j = s.get(Job, "abc")
        assert j.active_since is None and j.elapsed >= 7 and j.activity


def test_scheduler_backpressure(monkeypatch):
    with Session.begin() as s:
        s.add_all([job("a"), job("b")])
    monkeypatch.setenv("QUEUE_SLOTS", "2")
    monkeypatch.setattr(worker.stage, "apply_async", lambda **kw: None)
    assert worker.dispatch(1)
    assert not worker.dispatch(1)
    assert worker.dispatch(2)


def test_redelivery_preserves_time_until_last_checkpoint(monkeypatch):
    with Session.begin() as s:
        s.add(
            job(
                "retry", status="SUMMARIZING", elapsed=7, active_since=100, activity=150
            )
        )
    monkeypatch.setattr(worker, "perform", lambda j, s: None)
    worker.run("retry", 0)
    with Session() as s:
        assert 57 <= s.get(Job, "retry").elapsed < 70


def test_shared_gateway_does_not_read_history(monkeypatch):
    monkeypatch.delenv("FRAMELEAF_INSIGHTS")
    monkeypatch.setattr(insights, "history", lambda s: pytest.fail("shared history"))
    with Session.begin() as s:
        s.add(job("shared", status="TRANSCRIBING", duration_sec=120))
    assert TestClient(app).get("/jobs/shared").json()["eta_seconds"] is None


def test_partial_gpu_data(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        insights.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(stdout="N/A, 990, 1000\n62, N/A, 500\n"),
    )
    assert insights.gpu() == (62, 99)


def test_crash_before_pause():
    from notes.api import sign

    with Session.begin() as s:
        s.add(
            job(
                "clock", status="SUMMARIZING", elapsed=7, active_since=100, activity=150
            )
        )
    client = TestClient(app)
    for action in ("pause", "resume"):
        result = client.post(
            "/jobs/clock/control",
            json={"action": action, "control_key": sign("control:clock")},
        )
        assert result.json()["elapsed_seconds"] == 57
