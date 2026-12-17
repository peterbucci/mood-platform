from pathlib import Path
from unittest.mock import Mock

import pytest
from app.demo import server
from app.dependencies import get_diary_service
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "key",
    ["DATABASE_URL", "DEMO_DATABASE_URL", "OWNER_API_KEY", "OWNER_USER_ID", "GOOGLE_HEALTH_SYNC"],
)
def test_refuses_inherited_configuration(monkeypatch: pytest.MonkeyPatch, key: str):
    monkeypatch.setenv("WEARABLE_MODE", "demo")
    monkeypatch.setenv(key, "unrelated")
    with pytest.raises(RuntimeError, match="dedicated"):
        server.configure()


def test_refuses_wrong_database_before_migrations(monkeypatch: pytest.MonkeyPatch):
    session = Mock()
    session.scalar.return_value = "mood"
    monkeypatch.setattr(server, "Session", lambda engine: session)
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    upgrade = Mock()
    monkeypatch.setattr(server.command, "upgrade", upgrade)
    with pytest.raises(RuntimeError, match="mood_demo_walkthrough"):
        server.initialize(Mock())
    upgrade.assert_not_called()


def test_local_walkthrough_limits_origins_and_methods(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    # Exercise the ASGI boundary without starting a database or running a migration.
    (tmp_path / "index.html").write_text("Synthetic diary")
    monkeypatch.setenv("OWNER_API_KEY", "x" * 40)
    app = server.create_app(tmp_path)
    api = next(route.app for route in app.routes if route.path == "/api")
    diary = Mock()
    diary.history.return_value = []
    api.dependency_overrides[get_diary_service] = lambda: diary
    client = TestClient(app, base_url=server.ORIGIN)
    assert client.get("/trends").text == "Synthetic diary"
    navigation = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
    }
    assert client.get("/diary", headers=navigation).text == "Synthetic diary"
    assert client.get("/api/diary", headers=navigation).status_code == 403
    assert client.get("/demo-ready").json() == {"demo": True}
    response = client.get("/api/diary")
    assert response.json() == [] and response.headers["cache-control"] == "no-store"
    assert "connect-src 'self'" in response.headers["content-security-policy"]
    diary.history.assert_called_once()
    for headers in (
        {"Host": "elsewhere.invalid"},
        {"Origin": "https://elsewhere.invalid"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Authorization": "Bearer unexpected"},
    ):
        assert client.get("/api/diary", headers=headers).status_code == 403
    assert client.post("/api/diary", json={}).status_code == 403
    own = {"Origin": server.ORIGIN}
    assert client.post("/api/diary", headers=own, json={}).status_code == 422
    for path in ("/google-health/oauth/start", "/diary/pilot/start", "/diary/ratings/export"):
        assert client.post("/api" + path, headers=own).status_code == 404
    assert client.get("/api/owner/session").status_code == 404
    assert client.get("/api/diary/summary").status_code == 422
    assert client.get("/api/diary/../google-health/oauth/start").status_code == 404
    diary.history.assert_called_once()
