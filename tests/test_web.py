import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import web

TOKEN = "s3cret-for-tests"


@pytest.fixture
def client(conn, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", TOKEN)
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    return TestClient(web.app)


def seed(conn, pos_value=8_000):
    now = datetime.now(timezone.utc)
    conn.execute("insert into equity (at, equity, cash, positions) values (%s, 100000, 92000, %s)",
                 [now, f'{{"ACME": {{"qty": 160, "price": 50, "value": {pos_value}}}}}'])
    nid = conn.execute("insert into news (feed,url,headline,published_at) values "
                       "('alpaca','https://www.benzinga.com/acme','Acme beats',now()) returning id").fetchone()[0]
    sid = conn.execute("insert into signals (news_id,ticker,reason,source_key,trust,score,decision) values "
                       "(%s,'ACME','Acme beat. Beats lift prices.','alpaca:earnings',0.6,0.54,'entered') returning id",
                       [nid]).fetchone()[0]
    conn.execute("insert into trades (signal_id,ticker,qty,entry_px,opened_at,due_at) values (%s,'ACME',160,50,%s,%s)",
                 [sid, now, now + timedelta(days=1)])
    conn.execute("insert into ticks (ok) values (true)")


def test_every_route_200(client, conn):
    seed(conn)
    for path in ["/", "/karthik", "/family/1", "/summary", "/health"]:
        assert client.get(path).status_code == 200, path


def test_routes_200_on_empty_db(client):
    for path in ["/", "/karthik", "/family/1", "/summary", "/health"]:
        assert client.get(path).status_code == 200, path


def test_karthik_shows_news_url(client, conn):
    seed(conn)
    assert "https://www.benzinga.com/acme" in client.get("/karthik").text


def test_family_share(client, conn):
    seed(conn)
    assert "7.14%" in client.get("/family/1").text
    assert client.get("/family/99").status_code == 404


def test_summary_rules_held(client, conn):
    seed(conn)
    assert "All rules held" in client.get("/summary").text


def test_summary_names_broken_rule(client, conn):
    seed(conn, pos_value=12_000)
    text = client.get("/summary").text
    assert "All rules held" not in text and "10%" in text and "ACME" in text


def test_tick_auth(client, monkeypatch):
    calls = []
    monkeypatch.setattr(web, "run_tick", lambda: calls.append(1) or {"ok": True})
    assert client.post("/api/tick").status_code == 401
    assert client.post("/api/tick", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert calls == []
    r = client.post("/api/tick", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and calls == [1]


def test_tick_rejected_when_secret_unset(client, monkeypatch):
    calls = []
    monkeypatch.setattr(web, "run_tick", lambda: calls.append(1) or {})
    monkeypatch.delenv("CRON_SECRET")
    assert client.post("/api/tick", headers={"Authorization": "Bearer "}).status_code == 401 and calls == []


def test_health_has_no_deep_checks(client):
    r = client.get("/health?deep=1", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and "checks" not in r.json()
    assert not hasattr(web, "_deep_checks")


def test_scope_shows_pilot_dates_from_env(client, monkeypatch):
    monkeypatch.setenv("PILOT_START", "2026-12-14")
    monkeypatch.setenv("PILOT_END", "2026-12-21")
    assert "14 Dec – 21 Dec" in client.get("/").text


def test_rules_check_a_news_link_on_every_buy(client, conn):
    seed(conn)
    text = client.get("/summary").text
    assert "A news link on every buy" in text and "1 of 1 buys" in text


def test_overview_compares_with_spy(client, conn):
    seed(conn)
    conn.execute("insert into benchmark (day, spy_open) values ('2026-12-14', 690)")
    conn.execute("update equity set spy = 700")
    text = client.get("/").text
    assert "S&amp;P 500" in text and "+1.45%" in text
