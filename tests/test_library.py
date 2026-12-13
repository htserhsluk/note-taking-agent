import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from notes import media, notion
from notes.api import app
from notes.store import Base, Job, Session, engine

client = TestClient(app)
token = {"notion_token": "fixture"}


@pytest.fixture(autouse=True)
def db():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


def test_playlist_only_accepts_ids(monkeypatch):
    assert (
        client.get("/playlist", params={"key": "https://example.org/"}).status_code
        == 400
    )

    def extract(self, url, download):
        assert url == "https://www.youtube.com/playlist?list=PLabcdefghijk"
        assert self.params["extract_flat"] and not download
        return {
            "entries": [
                None,
                {"id": "abcdefghijk", "title": "One"},
                {"id": "abcdefghijk"},
                {"id": "bad"},
            ]
        }

    monkeypatch.setattr(media.YouTube, "extract_info", extract)
    result = client.get("/playlist?key=PLabcdefghijk")
    assert result.json()["videos"] == [{"id": "abcdefghijk", "title": "One"}]


def test_export_uses_current_notion_access(monkeypatch):
    body = {**token, "jobs": ["one"]}
    assert client.post("/export", json=body).status_code == 404
    with Session.begin() as s:
        s.add(
            Job(
                id="one",
                token="",
                parent="test",
                video_id="abcdefghijk",
                video_title="../Graphs",
                status="COMPLETED",
                result={
                    "notion_page_url": "https://app.notion.com/p/Graphs-" + "a" * 32
                },
            )
        )

    def api(auth, method, path, **kw):
        assert auth == "fixture" and method == "GET"
        assert path == "blocks/" + "a" * 32 + "/children"
        return {
            "results": [
                {
                    "type": "heading_2",
                    "heading_2": {"rich_text": [{"plain_text": "Vectors"}]},
                },
                {"type": "image", "image": {"caption": [{"plain_text": "A plot"}]}},
            ]
        }

    monkeypatch.setattr(notion, "api", api)
    reply = client.post("/export", json=body)
    assert reply.status_code == 200
    assert (
        "## Vectors" in reply.json()["notes"][0]
        and "A plot" in reply.json()["notes"][0]
    )
    archive = client.post("/export", json={**body, "archive": True})
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        assert z.namelist() == ["01-abcdefghijk.md"]
        assert b"Vectors" in z.read(z.namelist()[0])


def test_style_affects_cache():
    data = {**token, "youtube_url": "https://youtu.be/abcdefghijk"}
    assert client.post("/jobs", json={**data, "style": "custom"}).status_code == 400
    first = client.post("/jobs", json=data).json()
    second = client.post("/jobs", json={**data, "style": "revision"}).json()
    assert first["job_id"] != second["job_id"]
    with Session() as s:
        assert s.get(Job, second["job_id"]).payload["style"] == "revision"


def test_midcourse_playlist_page(monkeypatch):
    def extract(self, url, download):
        assert self.params["playliststart"] == 51 and self.params["playlistend"] == 100
        return {"entries": [{"id": f"{i:011}"} for i in range(50)]}

    monkeypatch.setattr(media.YouTube, "extract_info", extract)
    result = client.get("/playlist?key=PLabcdefghijk&start=51").json()
    assert result["more"] and len(result["videos"]) == 50


def test_style_in_prompt(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "fixture")

    def llm(endpoint, **kw):
        assert "recall questions" in kw["json"]["messages"][0]["content"]
        return {"choices": [{"message": {"content": "{}"}}]}

    monkeypatch.setattr(media, "llm", llm)
    assert media.ask([[0, "Photosynthesis"]], "revision") == {}
