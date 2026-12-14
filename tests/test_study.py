import os

import pytest
from fastapi.testclient import TestClient

from notes import study
from notes.api import app
from notes.store import Base, Fatal, Job, Session, engine

client = TestClient(app)
scope = "a" * 64
body = {"scope": scope, "notion_token": "fixture", "jobs": ["one"], "query": "vector"}


def test_passage_timing():
    chunks = list(
        study.passages(
            [
                ("heading_2", "Introduction"),
                ("bulleted_list_item", "Rotation preserves length."),
                ("image", "2:05.75 · Rotated axes"),
                ("image", "1:99 · Bad clock"),
                ("paragraph", "x" * 1200),
            ]
        )
    )
    assert chunks[0] == ("Introduction — Rotation preserves length.", None)
    assert chunks[1] == ("Rotated axes", 125)
    assert chunks[2][1] is None
    assert max(len(line) for line, _ in chunks) <= 500


def test_citations(monkeypatch):
    sources = [{"text": "Rotation preserves length."}, {"text": "The origin is fixed."}]
    monkeypatch.setattr(
        study, "generate", lambda *a: {"answer": "Unrelated", "sources": [42]}
    )
    assert study.answer("query", sources)["sources"] == []
    monkeypatch.setattr(
        study,
        "generate",
        lambda *a: {"answer": "The origin is fixed.", "sources": [2, 2]},
    )
    assert study.answer("query", sources)["sources"] == sources[1:]


def test_no_evidence(monkeypatch):
    monkeypatch.setattr(study, "generate", lambda *a: pytest.fail("No evidence"))
    assert not study.answer("unknown", [])["sources"]


def test_recheck_access(monkeypatch):
    monkeypatch.setenv("STUDY_DB", "offline")
    Base.metadata.create_all(engine)
    try:
        with Session.begin() as session:
            session.add(
                Job(
                    id="one",
                    token="",
                    video_id="abcdefghijk",
                    parent="x",
                    video_title="Graphs",
                    result={"notion_page_url": "https://notion.so/" + "a" * 32},
                )
            )

        def deny(*a, **kw):
            raise Fatal("NOTION_403")

        monkeypatch.setattr(study.notion, "api", deny)
        assert client.post("/study/search", json=body).status_code == 403
        assert (
            client.post("/study/search", json={**body, "scope": "short"}).status_code
            == 400
        )
    finally:
        Base.metadata.drop_all(engine)


@pytest.mark.skipif(os.getenv("TEST_POSTGRES") != "1", reason="Requires Docker")
def test_vector_isolation(monkeypatch):
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("pgvector/pgvector:pg16", driver="psycopg") as db:
        monkeypatch.setenv("STUDY_DB", db.get_connection_url().replace("+psycopg", ""))
        x, y = [1.0] + [0.0] * 383, [0.0, 1.0] + [0.0] * 382
        study.replace(scope, {"one": [("left", None, x), ("right", 61, y)]})
        study.replace("b" * 64, {"one": [("private", None, y)]})
        assert study.nearest(scope, ["one"], y)[0] == ("one", "right", 61)
        assert not study.nearest(scope, ["other"], x)
        study.replace(scope, {"one": [("new", None, x)]})
        assert not study.nearest(scope, ["one"], y)
        assert study.nearest(scope, ["one"], y, "new") == [("one", "new", None)]
        study.replace(scope, {"one": [("note", None, x), ("C++", 33, y, 1)]})
        assert study.nearest(scope, ["one"], x, "C++")[0][1] == "C++"
        with study.database() as conn:
            conn.execute(
                "UPDATE passages SET expires=now()-interval '1 day' WHERE expires IS NOT NULL"
            )
        assert not study.nearest(scope, ["one"], y, "C++")
        assert study.nearest(scope, ["one"], x)
        before = study.revision(scope)
        study.erase(scope)
        with pytest.raises(study.Cleared):
            study.replace(scope, {"one": [("late", None, x)]}, before)
        assert not study.nearest(scope, ["one"], x)
        assert study.nearest("b" * 64, ["one"], y)


def test_citation_alone_falls_back_to_excerpt(monkeypatch):
    sources = [{"text": "Rotation preserves length."}]
    monkeypatch.setattr(study, "generate", lambda *a: {"answer": "[1]", "sources": [1]})
    assert "preserves length" in study.answer("What stays the same?", sources)["answer"]


def test_refresh_empty_page(monkeypatch):
    Base.metadata.create_all(engine)
    try:
        with Session.begin() as session:
            session.add(
                Job(
                    id="one",
                    token="",
                    video_id="abcdefghijk",
                    parent="x",
                    video_title="Graphs",
                    result={"notion_page_url": "https://notion.so/" + "a" * 32},
                )
            )
        monkeypatch.setenv("STUDY_DB", "fixture")
        monkeypatch.setattr(study.notion, "api", lambda *a, **k: {"results": []})
        saved = []
        monkeypatch.setattr(study, "replace", lambda *args, **kw: saved.append(args[1]))
        monkeypatch.setattr(study, "revision", lambda owner: 0, raising=False)
        assert client.post("/study/index", json=body).json() == {"count": 0}
        assert saved == [{"one": []}]
    finally:
        Base.metadata.drop_all(engine)


def test_transcript_chunks():
    chunks = list(study.transcript([[3.7, "Alpha"], [7, "Beta"], [70, "x" * 800]]))
    assert chunks[0] == ("Alpha Beta", 3)
    assert "".join(t for t, _ in chunks[1:]) == "x" * 800
    assert all(ts == 70 and len(t) <= 390 for t, ts in chunks[1:])


def test_grounded(monkeypatch):
    sources = [{"text": "Rotation preserves length.", "seconds": 12}]
    monkeypatch.setattr(
        study,
        "generate",
        lambda *a: {"answer": "Rotation increases length by 20%.", "sources": [1]},
    )
    assert (
        "20%" not in study.answer("How does rotation affect length?", sources)["answer"]
    )
    assert not study.answer("How many planets orbit Mars?", sources)["sources"]


def test_history():
    req = study.Study(
        **{**body, "query": "Why is that?", "history": ["What is a vector?"]}
    )
    assert "vector" in study.context(req)
    assert "Why" in study.context(req)
    assert (
        client.post("/study/index", json={**body, "retention_days": 366}).status_code
        == 400
    )


def test_screenshot(monkeypatch):
    from notes import media

    calls = []

    def vision(path, **kw):
        calls.append(kw)
        return {"response": "A red triangle. Unfinished", "done_reason": "length"}

    monkeypatch.setattr(media, "local", vision)
    assert (
        media.describe("jpeg", "Geometry")
        == "Vision model: A red triangle. • Lecture: Geometry"
    )
    assert calls[0]["images"] == ["jpeg"]
    assert calls[0]["options"]["num_gpu"] == 0
    assert calls[0]["keep_alive"] == "1m"


def test_quiz(monkeypatch):
    sources = [
        {"text": "Rotation preserves length."},
        {"text": "Gravity attracts masses."},
        {"text": "Light travels in waves."},
    ]

    def model(path, **kw):
        assert "hard" in str(kw)
        assert kw["format"]["properties"]["questions"]["minItems"] >= 1
        return {
            "message": {
                "content": '{"questions":[{"id":1,"question":"Which transformation preserves distance?","explanation":"Fact 1 provides the reason."},{"id":99,"question":"Invalid?"},{"id":2,"question":"What is shown by option 1?"},{"id":3,"question":"What travels?","explanation":"Choice 2 is correct."}]}'
            }
        }

    monkeypatch.setattr(study, "local", model)
    cards = study.quiz(sources, "hard")
    assert len(cards) == 1 and cards[0]["answer"] == sources[0]["text"]
    assert cards[0]["explanation"] == "The lecture provides the reason."
    assert len(set(cards[0]["options"])) == 3 and cards[0]["explanation"]


def test_local_transcript_fallback(monkeypatch):
    from notes import media

    monkeypatch.setattr(media, "fetch", lambda *a, **kw: {"duration": 301})
    monkeypatch.setattr(media, "llm", lambda *a, **kw: pytest.fail("Hosted call"))

    def segment(audio, offset, *, offline):
        assert offline
        return [{"start": 0.5, "text": "Spoken"}, {"start": 301, "text": "Invalid"}]

    monkeypatch.setattr(media, "audio_segment", segment)
    assert study.lecture("abcdefghijk") == [("Spoken", 0), ("Spoken", 300)]


def test_vision_fallback(monkeypatch):
    from types import SimpleNamespace

    from notes import media

    warnings = []
    j = SimpleNamespace(
        payload={"frames": [{"timestamp_sec": 5, "caption": "Lecture"}]},
        duration_sec=60,
        warn=lambda *a: warnings.append(a),
    )
    monkeypatch.setenv("FRAMELEAF_VISION", "1")
    monkeypatch.setattr(media, "download", lambda *a: "video")
    monkeypatch.setattr(media.visual, "select", lambda *a: (5, b"image"))
    monkeypatch.setattr(media, "local", lambda *a, **kw: {"response": ""})
    media.extract(j, None)
    assert j.payload["frames"][0]["caption"] == "Lecture"
    assert warnings == [("VISION_UNAVAILABLE", 5)]


def test_mixed_citations(monkeypatch):
    sources = [{"text": "Unrelated."}, {"text": "Length is preserved."}]
    monkeypatch.setattr(
        study, "generate", lambda *a: {"answer": sources[1]["text"], "sources": [1, 2]}
    )
    assert study.answer("What stays the same?", sources)["sources"] == sources[1:]


def test_clear_during_lookup(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace

    generation = [0]
    monkeypatch.setattr(study, "revision", lambda _: generation[0])

    def get(*args):
        generation[0] += 1
        return SimpleNamespace(
            video_title="Vectors",
            video_id="abcdefghijk",
            result={"notion_page_url": "https://notion.so/" + "a" * 32},
        )

    @contextmanager
    def lookup():
        yield SimpleNamespace(get=get)

    def replace(scope, updates, expected):
        if expected != generation[0]:
            raise study.Cleared

    monkeypatch.setattr(study, "Session", lookup)
    monkeypatch.setattr(study, "replace", replace)
    monkeypatch.setattr(study.notion, "api", lambda *a, **kw: {"results": []})
    with pytest.raises(study.Cleared):
        study.run("index", study.Study(**body))


def test_optional_download(monkeypatch, capsys):
    import subprocess

    from tools import start

    def unavailable(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "pull")

    monkeypatch.setattr(start.subprocess, "run", unavailable)
    start.pull(["ollama"], "moondream")
    assert "caption" in capsys.readouterr().out
    with pytest.raises(subprocess.CalledProcessError):
        start.pull(["ollama"], "all-minilm")
