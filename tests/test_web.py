from fastapi.testclient import TestClient


def client(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret-for-tests")
    from app.web import app
    return TestClient(app)


def test_health_ok(monkeypatch):
    assert client(monkeypatch).get("/health").status_code == 200


def test_tick_rejects_missing_or_wrong_token(monkeypatch):
    c = client(monkeypatch)
    assert c.post("/api/tick").status_code == 401
    assert c.post("/api/tick", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_tick_rejects_when_secret_unset(monkeypatch):
    c = client(monkeypatch)
    monkeypatch.delenv("CRON_SECRET")
    assert c.post("/api/tick", headers={"Authorization": "Bearer "}).status_code == 401


def test_tick_accepts_right_token(monkeypatch):
    r = client(monkeypatch).post("/api/tick", headers={"Authorization": "Bearer s3cret-for-tests"})
    assert r.status_code == 200 and r.json()["ok"] is True
