"""One stateless, idempotent cycle. Every step is a 'due' check; a missed or repeated tick is harmless."""
import imaplib
import os
import re
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from app import db, inbox, learning, llm as llm_mod, market, news as news_mod, rules
from app.config import AUTHORISED_SENDER, DEFAULT_PILOT_END, DEFAULT_PILOT_START, MAX_LLM_CALLS_PER_TICK, NEWS_MAX_AGE_H

ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")


@dataclass
class Deps:
    conn: object
    broker: object
    llm: object                                  # anthropic client (or a fake with .messages.create)
    fetch_news: Callable                         # now_utc -> (list[NewsItem], list[str] errors)
    send: Callable                               # (to, subject, body)
    imap_fetch: Callable                         # () -> list[(Mail, ack_callable)]
    settings_env: dict
    clock: Callable                              # monotonic seconds
    report: Callable | None = None               # (conn, broker, now_ist) -> bool


def _d(s: str) -> date:
    return date.fromisoformat(s)


def tick(deps: Deps, now_utc: datetime, budget_s: float = 20.0) -> dict:
    conn, broker = deps.conn, deps.broker
    start = deps.clock()
    out = {"steps": [], "errors": [], "warnings": []}

    def over_budget() -> bool:
        return deps.clock() - start > budget_s

    def step(name, fn, skippable=False):
        if skippable and over_budget():
            out["steps"].append(f"{name}: skipped (time budget)")
            return
        try:
            fn()
            out["steps"].append(name)
        except Exception as e:  # one failure never stops later steps
            out["errors"].append(f"{name}: {type(e).__name__}: {e}"[:300])

    if not db.claim_lock(conn):
        return {"skipped": "locked"}
    try:
        broker.assert_paper()
        env = deps.settings_env
        pilot_start = _d(env.get("PILOT_START") or DEFAULT_PILOT_START)
        pilot_end = _d(env.get("PILOT_END") or DEFAULT_PILOT_END)
        now_et, now_ist = now_utc.astimezone(ET), now_utc.astimezone(IST)
        ctx = {}

        def setup():
            _, ctx["is_open"] = broker.clock()
            ctx["days"] = broker.trading_days(pilot_start, pilot_end)
            ctx["version"], ctx["s"], ctx["note"] = db.active_settings(conn)
            tag = f"no_margin_configured {now_et.date()}"
            if not conn.execute("select 1 from ticks where error = %s", [tag]).fetchone():
                broker.configure_no_margin()
                conn.execute("insert into ticks (ok, error) values (true, %s)", [tag])
        step("setup", setup)
        if "s" not in ctx:
            raise RuntimeError("setup failed: " + "; ".join(out["errors"]))
        s = ctx["s"]
        log_cost = llm_mod.cost_logger(conn)

        step("reconcile", lambda: _reconcile(conn, broker, now_utc))
        step("inbox", lambda: _inbox(deps, log_cost), skippable=True)
        if ctx["is_open"]:
            step("exits", lambda: _exits(conn, broker, now_utc, now_et, pilot_end, s, ctx["version"]))
        step("ingest", lambda: _ingest_and_label(deps, now_utc, ctx["note"], log_cost, over_budget, out),
             skippable=True)
        step("entries", lambda: _entries(conn, broker, now_utc, now_et, ctx, pilot_end, out, over_budget),
             skippable=True)
        step("equity", lambda: _equity_snapshot(conn, broker, now_utc))
        step("benchmark", lambda: _benchmark(conn, broker, pilot_start, now_utc), skippable=True)
        if deps.report:
            step("report", lambda: _report(deps, now_ist, ctx["days"], pilot_end, s))
    except Exception as e:
        out["errors"].append(f"tick: {type(e).__name__}: {e}"[:300])
    finally:
        try:
            conn.execute("insert into ticks (ok, error) values (%s, %s)",
                         [not out["errors"], "; ".join(out["errors"])[:2000] or None])
        finally:
            db.release_lock(conn)
    return out


BENCHMARK = "SPY"

# --- steps -------------------------------------------------------------------------------------------

def _close_trade(conn, trade_id, qty, entry_px, prior_pnl, exit_px, reason, source_key, now_utc):
    pnl = float(prior_pnl or 0) + (exit_px - float(entry_px)) * qty
    conn.execute("update trades set exit_px=%s, closed_at=%s, exit_reason=%s, pnl=%s where id=%s",
                 [exit_px, now_utc, reason, pnl, trade_id])
    if source_key:
        learning.record_outcome(conn, source_key, pnl)


def _reconcile(conn, broker, now_utc):
    """Open trades whose position is gone at the broker are closed with the real fill."""
    held = broker.positions()
    rows = conn.execute(
        "select t.id, t.ticker, t.qty, t.entry_order_id, t.entry_px, t.opened_at, t.pnl, s.source_key "
        "from trades t join signals s on s.id = t.signal_id where t.closed_at is null").fetchall()
    for tid, ticker, qty, oid, entry_px, opened_at, pnl, skey in rows:
        if entry_px is None and oid:
            entry_px = broker.fill_price(oid)
            if entry_px is not None:
                conn.execute("update trades set entry_px=%s where id=%s", [entry_px, tid])
        if ticker in held:
            continue
        if entry_px is None:
            if now_utc - opened_at > timedelta(minutes=10):
                conn.execute("update trades set closed_at=%s, exit_reason='entry not filled', qty=0 where id=%s",
                             [now_utc, tid])
            continue
        fill = broker.last_exit_fill(ticker, opened_at)
        if fill:
            _close_trade(conn, tid, qty, entry_px, pnl, fill[0], fill[1], skey, now_utc)


def _inbox(deps, log_cost):
    parse = lambda subject, body, current=None: llm_mod.parse_email(deps.llm, subject, body, log_cost, current)
    for mail, ack in deps.imap_fetch():
        inbox.handle(deps.conn, mail, parse, deps.send)
        ack()


def _exits(conn, broker, now_utc, now_et, pilot_end, s, version):
    held = broker.positions()
    flatten = market.is_flatten_time(now_et, pilot_end) or s.get("close_all_now")
    q = "select ticker from trades where closed_at is null" + ("" if flatten else " and due_at <= %s")
    due = {r[0] for r in conn.execute(q, [] if flatten else [now_utc]).fetchall()}
    if s.get("close_all_now"):
        due |= set(held)  # Karthik asked to close everything
    for ticker in sorted(due & set(held)):
        broker.exit(ticker)  # retried on every tick until the position is gone
    if s.get("close_all_now"):
        conn.execute("insert into config_versions (settings, standing_note, note) "
                     "select settings || '{\"close_all_now\": false}'::jsonb, standing_note, 'close_all_now executed' "
                     "from config_versions where id = %s", [version])
    # trims: any position above the cap goes back to entry size
    equity, _ = broker.account()
    held = broker.positions()
    for ticker, sell_qty in rules.trims({t: (q, px) for t, (q, px, _) in held.items()}, equity, s).items():
        if broker.exit(ticker, sell_qty):
            px = held[ticker][1]
            row = conn.execute("select entry_px from trades where ticker=%s and closed_at is null "
                               "order by opened_at desc limit 1", [ticker]).fetchone()
            stop, tp = rules.bracket_prices(float(row[0]) if row and row[0] is not None else px, s)
            broker.protect(ticker, held[ticker][0] - sell_qty, stop, tp)
            conn.execute("update trades set qty = qty - %s, pnl = pnl + (%s - coalesce(entry_px, %s)) * %s "
                         "where id = (select id from trades where ticker=%s and closed_at is null "
                         "order by opened_at desc limit 1)", [sell_qty, px, px, sell_qty, ticker])


def _first_word(name: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9&']+", name or "") if w.lower() not in ("the",)]
    return words[0].lower() if words else ""


def _ingest_and_label(deps, now_utc, note, log_cost, over_budget, out):
    conn, broker = deps.conn, deps.broker
    try:
        items, errs = deps.fetch_news(now_utc)
        out["warnings"] += [f"news: {e}" for e in errs]   # a feed outage is a warning, not a failed tick
        news_mod.store_new(conn, news_mod.fresh(items, now_utc))
    except Exception as e:
        out["warnings"].append(f"news: {type(e).__name__}: {e}"[:300])
    rows = conn.execute(
        "select n.id, n.feed, n.url, n.headline, n.summary, n.published_at, n.symbols from news n "
        "left join signals s on s.news_id = n.id where s.id is null and n.published_at >= %s "
        "order by (n.feed = 'alpaca') desc, n.published_at desc limit %s",   # fresh news first; filings carry little text
        [now_utc - timedelta(hours=NEWS_MAX_AGE_H), MAX_LLM_CALLS_PER_TICK * 10]
    ).fetchall()
    cap = float(os.environ.get("LLM_DAILY_BUDGET_USD", "1.00"))
    day_start = now_utc.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    spent = float(conn.execute("select coalesce(sum(usd), 0) from costs where at >= %s", [day_start]).fetchone()[0])
    if rows and spent >= cap:   # emails are still read: a stop or pause must always get through
        out["warnings"].append(f"llm budget: ${spent:.2f} spent today (cap ${cap:.2f}); news labelling paused")
        return
    assets = broker.tradable_assets() if rows else {}
    calls = 0
    for nid, feed, url, headline, summary, published_at, symbols in rows:
        if over_budget() or calls >= MAX_LLM_CALLS_PER_TICK:
            break
        item = news_mod.NewsItem(feed, url, headline, summary, published_at, list(symbols or []))
        if item.symbols and not any(t in assets for t in item.symbols):   # e.g. London listings: no model call
            conn.execute("insert into signals (news_id, decision, decision_reason) values (%s,'rejected',"
                         "'no tradable US stock in the story') on conflict (news_id) do nothing", [nid])
            continue
        calls += 1
        lab = llm_mod.label_news(deps.llm, item, note, log_cost)
        if lab is None:
            conn.execute("insert into signals (news_id, decision, decision_reason) values (%s,'rejected',"
                         "'model gave no valid label') on conflict (news_id) do nothing", [nid])
            continue
        text = f"{headline} {summary}".lower()
        verified = (lab.ticker in assets and (not item.symbols or lab.ticker in item.symbols)
                    and _first_word(assets.get(lab.ticker, "")) != ""
                    and _first_word(assets[lab.ticker]) in text)
        key = learning.source_key(feed, lab.event_type)
        tr = learning.trust_for(conn, key)
        sc = learning.score(lab.materiality, lab.confidence, tr)
        decision, why = ("pending", None) if verified else ("rejected", "ticker not verified")
        if verified and not llm_mod.quote_in_text(lab.quote, f"{headline} {summary}"):
            decision, why = "rejected", "evidence quote not in the news"
        conn.execute(
            "insert into signals (news_id, ticker, event_type, sector, direction, materiality, confidence, reason, "
            "source_key, trust, score, decision, decision_reason, conflicts, quote) values "
            "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (news_id) do nothing",
            [nid, lab.ticker, lab.event_type, lab.sector, lab.direction, lab.materiality, lab.confidence,
             lab.reason, key, tr, sc, decision, why, lab.conflicts_with_note, lab.quote or None])


def _entries(conn, broker, now_utc, now_et, ctx, pilot_end, out, over_budget=lambda: False):
    s, days = ctx["s"], ctx["days"]
    conn.execute("update signals set decision='rejected', decision_reason='expired before an entry window' "
                 "where decision='pending' and created_at < %s", [now_utc - timedelta(hours=NEWS_MAX_AGE_H)])
    if not market.in_entry_window(now_et, days, pilot_end):
        return
    day_start = datetime.combine(now_et.date(), datetime.min.time(), tzinfo=ET)
    pending = conn.execute(
        "select s.id, s.ticker, s.sector, s.direction, s.score, s.conflicts, n.url from signals s "
        "join news n on n.id = s.news_id where s.decision='pending' order by s.score desc").fetchall()
    for sid, ticker, sector, direction, score, conflicts, url in pending:
        why = rules.quick_reject(ticker, sector, direction, float(score), bool(url), bool(conflicts), s)
        if why:  # no broker calls for ideas that fail on their own
            conn.execute("update signals set decision='rejected', decision_reason=%s where id=%s", [why, sid])
            continue
        if over_budget():
            break  # the rest stay pending for the next tick
        try:
            today = conn.execute("select ticker from trades where opened_at >= %s", [day_start]).fetchall()
            traded = {r[0] for r in today}
            equity, cash = broker.account()
            held = broker.positions()
            first = conn.execute("select equity from equity where at >= %s order by at asc limit 1",
                                 [day_start]).fetchone()
            acct = rules.Account(equity, cash, broker.open_buy_notional(), {t: v for t, (_, _, v) in held.items()},
                                 float(first[0]) if first else equity)
            price = broker.quote(ticker)
            prev_close, prev_dv = broker.prev_day(ticker)
            cand = rules.Candidate(ticker, price, prev_close, prev_dv, float(score), direction, sector,
                                   bool(url), bool(conflicts))
            ok, why = rules.check_entry(cand, acct, s, len(today), traded)
            qty = rules.size_entry(price, ticker, acct, s) if ok else 0
            if ok and qty == 0:
                ok, why = False, "no room (cap, cash or reserve)"
            if not ok:
                conn.execute("update signals set decision='rejected', decision_reason=%s where id=%s", [why, sid])
                continue
            stop, tp = rules.bracket_prices(price, s)
            oid = broker.enter(sid, ticker, qty, stop, tp)
            if not oid:
                conn.execute("update signals set decision='rejected', decision_reason='order rejected by broker' "
                             "where id=%s", [sid])
                continue
            due = market.due_at(now_et.date(), days, int(s["hold_days"]))
            conn.execute("insert into trades (signal_id, ticker, qty, entry_order_id, opened_at, due_at) "
                         "values (%s,%s,%s,%s,%s,%s) on conflict (signal_id) do nothing",
                         [sid, ticker, qty, oid, now_utc, due])
            conn.execute("update signals set decision='entered', decision_reason=%s where id=%s",
                         [f"bought {qty} at ~{price:.2f}, stop {stop}, target {tp}", sid])
        except Exception as e:
            out["errors"].append(f"entry {ticker}: {type(e).__name__}: {e}"[:300])
            conn.execute("update signals set decision_reason=%s where id=%s and decision='pending'",
                         [f"error, will retry: {type(e).__name__}"[:200], sid])


def _equity_snapshot(conn, broker, now_utc):
    if conn.execute("select 1 from equity where at > %s", [now_utc - timedelta(minutes=5)]).fetchone():
        return
    equity, cash = broker.account()
    pos = {t: {"qty": q, "price": px, "value": v} for t, (q, px, v) in broker.positions().items()}
    try:
        spy = broker.quote(BENCHMARK)
    except Exception:
        spy = None   # the benchmark is a comparison only; it never blocks the snapshot
    conn.execute("insert into equity (at, equity, cash, positions, spy) values (%s,%s,%s,%s,%s) on conflict do nothing",
                 [now_utc, equity, cash, Jsonb(pos), spy])


def _benchmark(conn, broker, pilot_start, now_utc):
    """Due check: record SPY's opening price on the pilot's first day once it is available."""
    if now_utc.astimezone(ET).date() < pilot_start or conn.execute(
            "select 1 from benchmark where day = %s", [pilot_start]).fetchone():
        return
    px = broker.day_open(BENCHMARK, pilot_start)
    if px:
        conn.execute("insert into benchmark (day, spy_open) values (%s,%s) on conflict do nothing", [pilot_start, px])


def _report(deps, now_ist, days, pilot_end, s):
    d = now_ist.date()
    reporting_day = d in days or d == pilot_end + timedelta(days=1)  # plus one final report after the last day
    sent = deps.conn.execute("select 1 from reports where ist_date = %s", [d]).fetchone() is not None
    if market.report_due(now_ist, s["report_time_ist"], reporting_day, sent):
        deps.report(deps.conn, deps.broker, now_ist)


# --- production wiring -------------------------------------------------------------------------------

def build_deps() -> Deps:
    import time

    import anthropic
    import httpx

    from app.broker import Broker

    conn = db.connect()
    http = httpx.Client(timeout=8)
    env = dict(os.environ)

    def fetch_news(now_utc):
        items, errs = [], []
        try:
            items += news_mod.fetch_alpaca(http, env["ALPACA_KEY"], env["ALPACA_SECRET"],
                                           now_utc - timedelta(hours=NEWS_MAX_AGE_H))
        except Exception as e:
            errs.append(f"alpaca news: {type(e).__name__}")
        try:
            ua = env.get("SEC_USER_AGENT", "Anchorline pilot")
            items += news_mod.fetch_edgar(http, ua, news_mod.load_cik_map(http, ua))
        except Exception as e:
            errs.append(f"edgar: {type(e).__name__}")
        return items, errs

    def imap_fetch():
        m = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=8)
        m.login(env["MAIL_ADDRESS"], env["MAIL_APP_PASSWORD"])
        known = lambda mid: conn.execute("select 1 from emails where message_id = %s", [mid]).fetchone() is not None
        since = _d(env.get("PILOT_START") or DEFAULT_PILOT_START)
        try:
            mails = inbox.fetch_from_sender(m, AUTHORISED_SENDER, since, known)
        finally:
            m.logout()
        return [(mail, lambda: None) for mail in mails]

    def report(conn_, broker_, now_ist):
        from app import report as report_mod
        return report_mod.send_daily(conn_, broker_, inbox.smtp_send, now_ist)

    return Deps(conn=conn, broker=Broker.from_env(), llm=anthropic.Anthropic(timeout=10, max_retries=1),
                fetch_news=fetch_news, send=inbox.smtp_send, imap_fetch=imap_fetch, settings_env=env,
                clock=time.monotonic, report=report)
