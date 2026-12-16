"""Fetch and normalise news: Alpaca News (Benzinga) and SEC EDGAR current 8-K filings."""
import html
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import feedparser

from app.config import NEWS_MAX_AGE_H

ALPACA_NEWS_URL = "https://data.alpaca.markets/v1beta1/news"
EDGAR_8K_URL = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K"
                "&company=&dateb=&owner=include&start=0&count=100&output=atom")
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"

_CIK = re.compile(r"\((\d{10})\)")
_TAGS = re.compile(r"<[^>]+>")


@dataclass
class NewsItem:
    feed: str
    url: str
    headline: str
    summary: str
    published_at: datetime
    symbols: list[str]


def _parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fetch_alpaca(http, key: str, secret: str, since: datetime) -> list[NewsItem]:
    r = http.get(ALPACA_NEWS_URL, timeout=8,
                 params={"start": since.isoformat().replace("+00:00", "Z"), "limit": 50, "sort": "desc",
                         "include_content": "false"},
                 headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
    r.raise_for_status()
    out = []
    for n in r.json().get("news", []):
        if not n.get("url") or not n.get("created_at"):
            continue
        out.append(NewsItem("alpaca", n["url"], n.get("headline", "").strip(), (n.get("summary") or "").strip(),
                            _parse_time(n["created_at"]), [s.upper() for s in n.get("symbols") or []]))
    return out


def load_cik_map(http, user_agent: str) -> dict[int, str]:
    r = http.get(SEC_TICKERS_URL, timeout=8, headers={"User-Agent": user_agent})
    r.raise_for_status()
    out = {}
    for row in r.json().values():
        out.setdefault(int(row["cik_str"]), row["ticker"].upper())
    return out


def fetch_edgar(http, user_agent: str, cik_map: dict[int, str]) -> list[NewsItem]:
    r = http.get(EDGAR_8K_URL, timeout=8, headers={"User-Agent": user_agent})
    r.raise_for_status()
    out, seen = [], set()
    for e in feedparser.parse(r.content).entries:
        m = _CIK.search(e.get("title", ""))
        ticker = cik_map.get(int(m.group(1))) if m else None
        url = e.get("link")
        if not ticker or not url or url in seen or not e.get("updated"):
            continue
        seen.add(url)
        summary = html.unescape(_TAGS.sub(" ", html.unescape(e.get("summary", ""))))
        summary = re.sub(r"\s+", " ", summary).strip()
        out.append(NewsItem("edgar", url, e["title"].strip(), summary, _parse_time(e["updated"]), [ticker]))
    return out


def fresh(items: list[NewsItem], now: datetime, max_age_h: float = NEWS_MAX_AGE_H) -> list[NewsItem]:
    cutoff = now - timedelta(hours=max_age_h)
    return [i for i in items if i.published_at >= cutoff]


def store_new(conn, items: list[NewsItem]) -> list[int]:
    ids = []
    for i in items:
        row = conn.execute(
            "insert into news (feed, url, headline, summary, published_at, symbols) values (%s,%s,%s,%s,%s,%s) "
            "on conflict (url) do nothing returning id",
            [i.feed, i.url, i.headline, i.summary, i.published_at, i.symbols]).fetchone()
        if row:
            ids.append(row[0])
    return ids
