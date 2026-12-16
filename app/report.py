"""Daily report: built from the DB + broker, sent once per IST date before the US open."""
import os
import sys
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app import db
from app.config import AUTHORISED_SENDER, DEFAULTS
from app.learning import trust

ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")
START_EQUITY = 100_000.0


def _fmt_t(t: datetime) -> str:
    return f"{t.astimezone(IST):%a %d %b %H:%M} IST / {t.astimezone(ET):%H:%M} ET"


def _gaps(conn, since: datetime) -> list[str]:
    rows = [r[0] for r in conn.execute("select at from ticks where ok and at >= %s order by at", [since]).fetchall()]
    out = []
    for a, b in zip(rows, rows[1:]):
        gap = (b - a).total_seconds() / 60
        mid = (a + (b - a) / 2).astimezone(ET)
        if gap > 15 and mid.weekday() < 5 and time(9, 30) <= mid.time() <= time(16, 0):
            out.append(f"WARNING: no successful tick for {gap:.0f} min ({_fmt_t(a)} to {_fmt_t(b)}).")
    return out


def build_daily(conn, broker, now_ist: datetime) -> tuple[str, str]:
    now = now_ist.astimezone(timezone.utc)
    last = conn.execute("select max(sent_at) from reports where ist_date < %s", [now_ist.date()]).fetchone()[0]
    since = last or (now - timedelta(days=1))
    dash = os.environ.get("PUBLIC_URL", "")
    L = []

    # Portfolio
    try:
        equity, cash = broker.account()
    except Exception:
        row = conn.execute("select equity, cash from equity order by at desc limit 1").fetchone()
        equity, cash = (float(row[0]), float(row[1])) if row else (START_EQUITY, START_EQUITY)
    prev = conn.execute("select equity from equity where at <= %s order by at desc limit 1",
                        [now - timedelta(days=1)]).fetchone()
    L.append("PORTFOLIO")
    L.append(f"  Equity ${equity:,.2f}, cash ${cash:,.2f}. Return since start: {(equity / START_EQUITY - 1) * 100:+.2f}%"
             + (f", since yesterday: {(equity / float(prev[0]) - 1) * 100:+.2f}%." if prev else "."))
    done = conn.execute("select count(*) from trades where closed_at is not null and exit_reason <> 'entry not filled'"
                        ).fetchone()[0]
    L.append(f"  Completed trades so far: {done} of 20")

    opened = conn.execute(
        "select t.ticker, t.qty, t.entry_px, s.reason, n.url from trades t join signals s on s.id=t.signal_id "
        "join news n on n.id=s.news_id where t.opened_at > %s order by t.opened_at", [since]).fetchall()
    L.append("\nOPENED SINCE THE LAST REPORT")
    for tk, q, px, reason, url in opened:
        L.append(f"  BUY {tk} x{q} at {'~' if px is None else ''}{float(px or 0):.2f}\n    Why: {reason}\n    News: {url}")
    if not opened:
        L.append("  None.")

    closed = conn.execute(
        "select t.ticker, t.pnl, t.exit_reason, s.reason, n.url from trades t join signals s on s.id=t.signal_id "
        "join news n on n.id=s.news_id where t.closed_at > %s order by t.closed_at", [since]).fetchall()
    L.append("\nCLOSED SINCE THE LAST REPORT")
    for tk, pnl, why, reason, url in closed:
        L.append(f"  SELL {tk}: P&L ${float(pnl or 0):+,.2f} ({why})\n    Original reason: {reason}\n    News: {url}")
    if not closed:
        L.append("  None.")

    open_rows = conn.execute("select ticker, qty, entry_px, due_at from trades where closed_at is null order by due_at"
                             ).fetchall()
    L.append("\nOPEN POSITIONS")
    for tk, q, px, due in open_rows:
        L.append(f"  {tk} x{q} bought at {float(px or 0):.2f}; sells by {_fmt_t(due)}")
    if not open_rows:
        L.append("  None.")

    if not opened:
        reasons = conn.execute(
            "select decision_reason, count(*) from signals where created_at > %s and decision='rejected' "
            "group by 1 order by 2 desc limit 3", [since]).fetchall()
        why = "; ".join(f"{r} ({c}x)" for r, c in reasons) if reasons else "no qualifying news"
        L.append(f"\nNo trades since the last report because: {why}.")

    # Conditions
    _, s, note = db.active_settings(conn)
    L.append("\nCONDITIONS IN FORCE")
    L.append("  " + ", ".join(f"{k}={s[k]}" for k in DEFAULTS))
    L.append(f"  Standing note: {note or '(none)'}")
    changes = conn.execute(
        "select c.id, c.note, e.subject from config_versions c left join emails e on e.message_id=c.email_id "
        "where c.created_at > %s order by c.id", [since]).fetchall()
    for vid, cnote, subj in changes:
        L.append(f"  Changed (version {vid}): {cnote}" + (f" — from email '{subj}'" if subj else ""))

    mails = conn.execute("select from_addr, subject, action from emails where received_at > %s and from_addr = %s "
                         "order by received_at", [since, AUTHORISED_SENDER]).fetchall()   # never the owner's own mail
    L.append("\nEMAILS RECEIVED")
    for frm, subj, action in mails:
        L.append(f"  {frm}: '{subj}' -> {action}")
    if not mails:
        L.append("  None.")

    L.append("\nSOURCE TRUST (wins/losses -> trust)")
    srcs = conn.execute("select key, wins, losses from sources order by key").fetchall()
    for k, w, lo in srcs:
        L.append(f"  {k}: {w}/{lo} -> {trust(w, lo):.2f}")
    if not srcs:
        L.append("  No closed trades yet; every source starts at 0.60.")

    y = now_ist.date() - timedelta(days=1)
    y0 = datetime.combine(y, time(0), tzinfo=IST)
    llm_usd = float(conn.execute("select coalesce(sum(usd),0) from costs where at >= %s and at < %s",
                                 [y0, y0 + timedelta(days=1)]).fetchone()[0])
    host = float(os.environ.get("HOSTING_USD_PER_DAY", "0") or 0)
    L.append(f"\nCOST YESTERDAY ({y}): LLM ${llm_usd:.4f} + hosting ${host:.2f} = ${llm_usd + host:.4f}")

    last_ok = conn.execute("select max(at) from ticks where ok").fetchone()[0]
    L.append("\nSYSTEM HEALTH")
    L.append(f"  Last successful tick: {_fmt_t(last_ok) if last_ok else 'none yet'}")
    L += ["  " + g for g in _gaps(conn, since)]
    L.append(f"\nDashboard: {dash}")
    L.append("Paper trading only. No real money. Not investment advice.")
    return f"Anchorline pilot report – {now_ist.date()}", "\n".join(L)


def send_daily(conn, broker, smtp_send, now_ist: datetime) -> bool:
    subject, body = build_daily(conn, broker, now_ist)
    row = conn.execute("insert into reports (ist_date, body) values (%s, %s) on conflict do nothing returning ist_date",
                       [now_ist.date(), body]).fetchone()
    if not row:
        return False
    try:
        smtp_send(AUTHORISED_SENDER, subject, body, cc=os.environ.get("MAIL_ADDRESS") or None)
    except Exception:
        conn.execute("delete from reports where ist_date = %s", [now_ist.date()])  # next tick retries
        raise
    return True


if __name__ == "__main__" and "--send-now" in sys.argv:
    from app.broker import Broker
    from app.inbox import smtp_send
    with db.connect() as c:
        print("sent" if send_daily(c, Broker.from_env(), smtp_send, datetime.now(IST)) else "already sent today")
