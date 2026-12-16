from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import report
from tests.fakes import FakeBroker

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 16, 19, 31, tzinfo=IST)


class Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, to, subject, body, cc=None):
        self.sent.append((to, subject, body))


def test_quiet_day_says_why(conn):
    nid = conn.execute("insert into news (feed,url,headline,published_at) values ('alpaca','https://n/1','h',now()) "
                       "returning id").fetchone()[0]
    conn.execute("insert into signals (news_id, decision, decision_reason) values (%s,'rejected','score 0.2 below min 0.3')",
                 [nid])
    subject, body = report.build_daily(conn, FakeBroker(), NOW)
    assert "No trades since the last report because" in body and "score 0.2 below min 0.3" in body
    assert subject == "Anchorline pilot report – 2026-12-16"


def test_trade_day_has_link_and_reason(conn):
    b = FakeBroker(prices={"ACME": 50.0})
    nid = conn.execute("insert into news (feed,url,headline,published_at) values "
                       "('alpaca','https://www.benzinga.com/acme-beats','Acme beats',now()) returning id").fetchone()[0]
    sid = conn.execute("insert into signals (news_id,ticker,reason,source_key,decision) values "
                       "(%s,'ACME','Acme beat estimates. Beats lift prices.','alpaca:earnings','entered') returning id",
                       [nid]).fetchone()[0]
    conn.execute("insert into trades (signal_id,ticker,qty,entry_px,opened_at,due_at) values (%s,'ACME',10,50,now(),%s)",
                 [sid, datetime.now(timezone.utc) + timedelta(days=1)])
    _, body = report.build_daily(conn, b, NOW)
    assert "https://www.benzinga.com/acme-beats" in body and "Acme beat estimates" in body
    assert "Completed trades so far: 0 of 20" in body


def test_send_daily_once_per_ist_date(conn):
    out = Outbox()
    assert report.send_daily(conn, FakeBroker(), out, NOW) is True
    assert report.send_daily(conn, FakeBroker(), out, NOW + timedelta(minutes=5)) is False
    assert len(out.sent) == 1 and out.sent[0][0] == "squad_1@pg27.mesaschool.co"


def test_failed_send_is_retried_next_tick(conn):
    def boom(*a, **k):
        raise OSError("smtp down")
    try:
        report.send_daily(conn, FakeBroker(), boom, NOW)
    except OSError:
        pass
    out = Outbox()
    assert report.send_daily(conn, FakeBroker(), out, NOW) is True and len(out.sent) == 1


def test_gap_warning(conn):
    et = ZoneInfo("America/New_York")
    for h, m in [(10, 0), (10, 5), (10, 40)]:
        conn.execute("insert into ticks (at, ok) values (%s, true)", [datetime(2026, 12, 15, h, m, tzinfo=et)])
    _, body = report.build_daily(conn, FakeBroker(), NOW)
    assert "WARNING" in body and "35 min" in body


def test_report_lists_only_karthiks_emails(conn):
    conn.execute("insert into emails (message_id, from_addr, subject, action) values "
                 "('<a@x>', 'news@the-ken.com', 'Private newsletter', 'logged_other_sender'), "
                 "('<b@x>', 'squad_1@pg27.mesaschool.co', 'Cap to 5%', 'applied')")
    _, body = report.build_daily(conn, FakeBroker(), NOW)
    assert "Cap to 5%" in body and "Private newsletter" not in body and "the-ken" not in body
