from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app import news

FX = Path(__file__).parent / "fixtures"


def client(body: bytes, seen: list):
    def handler(req):
        seen.append(req)
        return httpx.Response(200, content=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_alpaca_drops_items_without_url_or_time_and_uppercases():
    seen = []
    items = news.fetch_alpaca(client((FX / "alpaca_news.json").read_bytes(), seen), "k", "s",
                              datetime(2026, 12, 16, tzinfo=timezone.utc))
    assert [i.url for i in items] == ["https://www.benzinga.com/news/1"]
    assert items[0].symbols == ["ACME"] and items[0].feed == "alpaca"
    assert seen[0].headers["APCA-API-KEY-ID"] == "k"


def test_edgar_maps_cik_and_drops_unknown():
    seen = []
    items = news.fetch_edgar(client((FX / "edgar_8k.atom").read_bytes(), seen), "Test UA a@b.c", {123456: "ACME"})
    assert len(items) == 1
    it = items[0]
    assert it.feed == "edgar" and it.symbols == ["ACME"] and "Results of Operations" in it.summary
    assert "<b>" not in it.summary
    assert seen[0].headers["User-Agent"] == "Test UA a@b.c"


def test_fresh_drops_old_items():
    now = datetime(2026, 12, 16, 20, tzinfo=timezone.utc)
    mk = lambda h: news.NewsItem("alpaca", f"u{h}", "h", "", now - timedelta(hours=h), [])
    assert [i.url for i in news.fresh([mk(1), mk(19)], now)] == ["u1"]


def test_store_new_returns_only_new_ids(conn):
    now = datetime(2026, 12, 16, 20, tzinfo=timezone.utc)
    a = news.NewsItem("alpaca", "https://x/1", "h", "s", now, ["ACME"])
    assert len(news.store_new(conn, [a])) == 1
    assert news.store_new(conn, [a]) == []
