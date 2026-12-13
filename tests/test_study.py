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
