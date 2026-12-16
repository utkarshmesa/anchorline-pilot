import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

from app import db
from app.news import NewsItem
from app.tick import Deps, tick
from tests.fakes import FakeBroker

ET = ZoneInfo("America/New_York")
ENV = {"PILOT_START": "2026-12-14", "PILOT_END": "2026-12-18"}
LABEL = {"ticker": "ACME", "event_type": "earnings", "sector": "Technology", "direction": "positive",
         "materiality": 5, "confidence": 0.9, "reason": "Acme beat. Beats lift prices.", "conflicts_with_note": False,
         "quote": "Acme Corp reported EPS above estimates"}


def et(d, h, m):
    return datetime(2026, 12, d, h, m, tzinfo=ET).astimezone(timezone.utc)


class FakeLLM:
    def __init__(self, label=LABEL):
        self.label, self.calls = label, 0
        self.messages = self

    def create(self, **kw):
        self.calls += 1
        return NS(content=[NS(type="text", text=json.dumps(self.label))], usage=NS(input_tokens=10, output_tokens=5))


def make(conn, broker=None, news=None, llm=None, clock=None, feed_error=False):
    broker = broker or FakeBroker(prices={"ACME": 50.0}, prev={"ACME": (49.5, 2_000_000)})
    broker.fake.assets = {"ACME": "Acme Corp"}

    def fetch_news(now):
        if feed_error:
            raise RuntimeError("feed down")
        return list(news or []), []

    return Deps(conn=conn, broker=broker, llm=llm or FakeLLM(), fetch_news=fetch_news, send=lambda *a: None,
                imap_fetch=lambda: [], settings_env=ENV, clock=clock or (lambda: 0.0), report=None)


def seed_trade(conn, broker, ticker="ACME", qty=10, due=None, opened=None, signal_no=1):
    nid = conn.execute("insert into news (feed,url,headline,published_at) values ('alpaca',%s,'Acme news',now()) "
                       "returning id", [f"https://n/{signal_no}"]).fetchone()[0]
    sid = conn.execute("insert into signals (news_id,ticker,event_type,source_key,decision,reason) "
                       "values (%s,%s,'earnings','alpaca:earnings','entered','r') returning id", [nid, ticker]).fetchone()[0]
    oid = broker.enter(sid, ticker, qty, 48.5, 53.0)
    conn.execute("insert into trades (signal_id,ticker,qty,entry_order_id,entry_px,opened_at,due_at) "
                 "values (%s,%s,%s,%s,50,%s,%s)", [sid, ticker, qty, oid, opened or et(15, 10, 0), due or et(16, 15, 30)])
    return sid


def item(n=1, published=None):
    return NewsItem("alpaca", f"https://news/{n}", "Acme Corp beats Q4 estimates",
                    "Acme Corp reported EPS above estimates.", published or et(16, 9, 0), ["ACME"])


def sells(b):
    return [o for o in b.fake.orders.values() if o.side == "sell" and o.order_type == "market"]


def test_overdue_exit_runs_after_restart(conn):
    d = make(conn)
    seed_trade(conn, d.broker, due=et(15, 15, 30))
    tick(d, et(16, 10, 30))
    assert len(sells(d.broker)) == 1 and "ACME" not in d.broker.fake.pos


def test_failed_exit_retried_next_tick(conn):
    d = make(conn)
    seed_trade(conn, d.broker, due=et(15, 15, 30))
    d.broker.fake.reject_sells = 1
    tick(d, et(16, 10, 30))
    assert "ACME" in d.broker.fake.pos
    assert conn.execute("select closed_at from trades").fetchone()[0] is None
    tick(d, et(16, 10, 35))
    assert "ACME" not in d.broker.fake.pos
    tick(d, et(16, 10, 40))  # reconcile marks it closed
    assert conn.execute("select exit_reason from trades").fetchone()[0] == "sell"


def test_no_double_entry_on_repeat_tick(conn):
    d = make(conn, news=[item()])
    tick(d, et(16, 10, 0))
    tick(d, et(16, 10, 5))
    buys = [o for o in d.broker.fake.orders.values() if o.side == "buy"]
    assert len(buys) == 1
    assert conn.execute("select count(*) from trades").fetchone()[0] == 1
    tr = conn.execute("select qty, due_at from trades").fetchone()
    assert tr[0] == 160 and tr[1] == et(17, 15, 30)  # 8% of 100k at $50; due next trading day 15:30 ET


def test_reconcile_stop_hit(conn):
    d = make(conn)
    seed_trade(conn, d.broker)
    d.broker.fake.fill_leg("ACME", "stop", 48.5)
    tick(d, et(16, 10, 30))
    px, reason, pnl = conn.execute("select exit_px, exit_reason, pnl from trades").fetchone()
    assert float(px) == 48.5 and reason == "stop" and float(pnl) == -15.0
    assert conn.execute("select losses from sources where key='alpaca:earnings'").fetchone()[0] == 1


def test_flatten_last_day(conn):
    b = FakeBroker(prices={"ACME": 50.0, "BETA": 20.0, "GAMA": 30.0})
    d = make(conn, broker=b)
    for i, t in enumerate(["ACME", "BETA", "GAMA"], 1):
        seed_trade(conn, b, ticker=t, due=et(18, 15, 30), signal_no=i)
    tick(d, et(18, 15, 31))
    assert len(sells(b)) == 3 and b.fake.pos == {}


def test_quiet_day_records_reasons(conn):
    d = make(conn, news=[item(1), item(2)], llm=FakeLLM({**LABEL, "direction": "neutral"}))
    tick(d, et(16, 10, 0))
    rows = conn.execute("select decision, decision_reason from signals").fetchall()
    assert len(rows) == 2 and all(r[0] == "rejected" and r[1] for r in rows)


def test_unverified_ticker_rejected(conn):
    d = make(conn, news=[item()], llm=FakeLLM({**LABEL, "ticker": "NVDA"}))
    tick(d, et(16, 10, 0))
    assert conn.execute("select decision_reason from signals").fetchone()[0] == "ticker not verified"


def test_feed_failure_does_not_stop_exits(conn):
    d = make(conn, feed_error=True)
    seed_trade(conn, d.broker, due=et(15, 15, 30))
    out = tick(d, et(16, 10, 30))
    assert len(sells(d.broker)) == 1 and out["warnings"] and not out["errors"]
    assert conn.execute("select ok from ticks order by id desc limit 1").fetchone()[0] is True


def test_budget_skips_late_steps_but_not_exits(conn):
    times = iter([0.0] + [21.0] * 100)
    llm = FakeLLM()
    d = make(conn, news=[item()], llm=llm, clock=lambda: next(times))
    seed_trade(conn, d.broker, due=et(15, 15, 30))
    tick(d, et(16, 10, 30))
    assert len(sells(d.broker)) == 1 and llm.calls == 0
    assert [o for o in d.broker.fake.orders.values() if o.side == "buy"].__len__() == 1  # only the seeded entry
    assert db.claim_lock(conn) is True  # lock released


def test_locked_tick_does_nothing(conn):
    d = make(conn)
    seed_trade(conn, d.broker, due=et(15, 15, 30))
    assert db.claim_lock(conn) is True
    assert tick(d, et(16, 10, 30)) == {"skipped": "locked"}
    assert sells(d.broker) == []


def test_equity_snapshot_written(conn):
    d = make(conn)
    tick(d, et(16, 10, 0))
    assert conn.execute("select count(*) from equity").fetchone()[0] == 1


def test_replayed_signal_hits_broker_and_db_guards(conn):
    """Simulate a crash after the order but before the decision was saved: the signal is pending again."""
    d = make(conn, news=[item()])
    tick(d, et(16, 10, 0))
    conn.execute("update trades set opened_at = opened_at - interval '1 day'")   # bypass 'already traded today'
    conn.execute("update signals set decision = 'pending'")
    tick(d, et(16, 10, 5))
    assert len([o for o in d.broker.fake.orders.values() if o.side == "buy"]) == 1   # client_order_id guard
    assert conn.execute("select count(*) from trades").fetchone()[0] == 1           # unique signal_id guard


def test_trim_reattaches_stop_to_remaining_shares(conn):
    d = make(conn)
    seed_trade(conn, d.broker, qty=240)          # 240 x $50 = 12% of equity, cap 10%
    tick(d, et(16, 10, 30))
    assert d.broker.fake.pos["ACME"] == 160
    legs = d.broker.fake.open_orders("ACME")
    assert sorted(o.order_type for o in legs) == ["limit", "stop"] and all(o.qty == 160 for o in legs)
    assert conn.execute("select qty from trades").fetchone()[0] == 160


def test_cheap_rejects_cost_no_broker_calls(conn):
    d = make(conn)
    calls = []
    real_quote = d.broker.quote
    d.broker.quote = lambda t: calls.append(t) or real_quote(t)
    for i in range(30):
        nid = conn.execute("insert into news (feed,url,headline,published_at) values ('alpaca',%s,'h',now()) "
                           "returning id", [f"https://q/{i}"]).fetchone()[0]
        conn.execute("insert into signals (news_id,ticker,sector,direction,score,decision) "
                     "values (%s,'ACME','Technology','neutral',0.9,'pending')", [nid])
    tick(d, et(16, 10, 0))
    assert [c for c in calls if c != "SPY"] == []   # one SPY quote per snapshot is the benchmark, not a signal
    assert conn.execute("select count(*) from signals where decision='rejected'").fetchone()[0] == 30


def test_entries_stop_when_over_budget(conn):
    from app import tick as tick_mod
    d = make(conn, news=[item()])
    tick(d, et(16, 9, 0))   # labels the item; outside the entry window, so it stays pending
    ctx = {"s": db.active_settings(conn)[1], "days": d.broker.trading_days(date(2026, 12, 14), date(2026, 12, 18))}
    out = {"errors": [], "warnings": []}
    tick_mod._entries(conn, d.broker, et(16, 10, 0), et(16, 10, 0).astimezone(ET), ctx, date(2026, 12, 18), out,
                      over_budget=lambda: True)
    assert [o for o in d.broker.fake.orders.values() if o.side == "buy"] == []
    assert conn.execute("select decision from signals").fetchone()[0] == "pending"


def test_invented_quote_is_rejected(conn):
    d = make(conn, news=[item()], llm=FakeLLM({**LABEL, "quote": "Acme doubles its revenue guidance"}))
    tick(d, et(16, 10, 0))
    assert conn.execute("select decision_reason from signals").fetchone()[0] == "evidence quote not in the news"


def test_quote_is_stored_with_the_signal(conn):
    tick(make(conn, news=[item()]), et(16, 10, 0))
    assert conn.execute("select quote from signals").fetchone()[0] == "Acme Corp reported EPS above estimates"


def test_daily_llm_budget_stops_labelling(conn, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "0.50")
    conn.execute("insert into costs (at, kind, usd) values (%s, 'label', 0.50)", [et(16, 9, 30)])
    llm = FakeLLM()
    out = tick(make(conn, news=[item()], llm=llm), et(16, 10, 0))
    assert llm.calls == 0 and any("budget" in w for w in out["warnings"])


def test_spy_benchmark_recorded(conn):
    b = FakeBroker(prices={"ACME": 50.0, "SPY": 700.0}, prev={"ACME": (49.5, 2_000_000)})
    b.fake_data.opens["SPY"] = {date(2026, 12, 14): 690.0}
    d = make(conn, broker=b)
    tick(d, et(16, 10, 0))
    tick(d, et(16, 10, 10))
    assert conn.execute("select day, spy_open from benchmark").fetchall() == [(date(2026, 12, 14), 690.0)]
    assert float(conn.execute("select spy from equity order by at desc limit 1").fetchone()[0]) == 700.0


def _news(n, feed="alpaca", published=None, symbols=("ACME",)):
    return NewsItem(feed, f"https://q/{feed}/{n}", "Acme Corp beats Q4 estimates",
                    "Acme Corp reported EPS above estimates.", published or et(16, 9, 0), list(symbols))


def _labelled(conn):
    return [r[0] for r in conn.execute(
        "select n.url from signals s join news n on n.id = s.news_id where s.ticker is not null order by n.url")]


def test_newest_news_is_read_first(conn, monkeypatch):
    monkeypatch.setattr("app.tick.MAX_LLM_CALLS_PER_TICK", 1)
    d = make(conn, news=[_news(1, published=et(16, 1, 0)), _news(2, published=et(16, 9, 0))])
    tick(d, et(16, 10, 0))
    assert _labelled(conn) == ["https://q/alpaca/2"]


def test_alpaca_news_is_read_before_filings(conn, monkeypatch):
    monkeypatch.setattr("app.tick.MAX_LLM_CALLS_PER_TICK", 1)
    d = make(conn, news=[_news(1, feed="edgar", published=et(16, 1, 0)), _news(2, published=et(16, 5, 0)),
                         _news(3, feed="edgar", published=et(16, 9, 0))])
    tick(d, et(16, 10, 0))
    assert _labelled(conn) == ["https://q/alpaca/2"]


def test_untradable_story_skips_the_model(conn):
    llm = FakeLLM()
    tick(make(conn, news=[_news(1, symbols=("FAN", "AT."))], llm=llm), et(16, 10, 0))
    assert llm.calls == 0
    assert conn.execute("select decision, decision_reason from signals").fetchone() == (
        "rejected", "no tradable US stock in the story")


def test_untradable_stories_do_not_use_up_model_reads(conn, monkeypatch):
    monkeypatch.setattr("app.tick.MAX_LLM_CALLS_PER_TICK", 1)
    d = make(conn, news=[_news(1, published=et(16, 1, 0), symbols=("FAN",)),
                         _news(2, published=et(16, 5, 0)),
                         _news(3, published=et(16, 9, 0), symbols=("AT.",))])
    tick(d, et(16, 10, 0))
    assert _labelled(conn) == ["https://q/alpaca/2"]
