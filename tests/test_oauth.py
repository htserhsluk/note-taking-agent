from fastapi.testclient import TestClient

from notes import remote
from notes.api import app


def test_exchange(monkeypatch):
    for key in ("NOTION_CLIENT_ID", "NOTION_CLIENT_SECRET", "NOTION_REDIRECT_URI"):
        monkeypatch.setenv(key, key)
    client = TestClient(app)
    assert "SECRET" not in client.get("/oauth/config").text
    assert client.post("/oauth/token", json={}).status_code == 400

    class Response:
        def json(self):
            return {
                "access_token": "token",
                "refresh_token": "refresh",
                "owner": "private",
            }

    monkeypatch.setattr(remote, "request", lambda *a, **kw: Response())
    for body in [{"code": "abc"}, {"refresh_token": "abc"}]:
        res = client.post("/oauth/token", json=body)
        assert res.json() == {"access_token": "token", "refresh_token": "refresh"}
        assert res.headers["cache-control"] == "no-store"
