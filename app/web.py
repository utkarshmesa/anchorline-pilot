"""FastAPI app: read-only dashboard (4 views), POST /api/tick (bearer secret), /health.
The web process never calls the broker: live positions come from the tick's latest snapshot row."""
import hmac
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates

from app import charts, db, learning
from app.config import DEFAULT_PILOT_END, DEFAULT_PILOT_START
from app.learning import trust

app = FastAPI(title="Anchorline pilot", docs_url=None, redoc_url=None, openapi_url=None)
templates = Jinja2Templates(directory=str(Path(__file__).with_name("templates")))
ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")
START = 100_000.0
FAMILIES = 14


def _t(t):
    return f"{t.astimezone(IST):%d %b %H:%M} IST · {t.astimezone(ET):%H:%M} ET" if t else ""


templates.env.filters["t"] = _t
templates.env.filters["tcolour"] = charts.ticker_colour
templates.env.filters["words"] = lambda v: str(v or "").replace("_", " ").capitalize()
templates.env.filters["usd"] = lambda v: charts.money(float(v or 0))
templates.env.filters["usd_signed"] = lambda v: charts.money(float(v or 0), sign=True)
templates.env.filters["pct"] = lambda v: f"{float(v or 0):+.2f}%".replace("-", "\u2212")
templates.env.filters["ist"] = lambda t: f"{t.astimezone(IST):%H:%M} IST"
templates.env.filters["et"] = lambda t: f"{t.astimezone(ET):%a %H:%M} ET" if t else "\u2013"


def _authorised(request: Request) -> bool:
    secret = os.environ.get("CRON_SECRET", "")
    given = request.headers.get("authorization", "")
    return bool(secret) and hmac.compare_digest(given.encode(), f"Bearer {secret}".encode())


def run_tick() -> dict:
    from app.tick import build_deps, tick
    deps = build_deps()
    try:
        return tick(deps, datetime.now(timezone.utc))
    finally:
        deps.conn.close()


@app.post("/api/tick")
def api_tick(request: Request):
    if not _authorised(request):
        return JSONResponse({"error": "unauthorised"}, status_code=401)
    return run_tick()


def _q(conn, sql, args=()):
    return conn.execute(sql, args).fetchall()


def _days() -> list[date]:
    d0 = date.fromisoformat(os.environ.get("PILOT_START") or DEFAULT_PILOT_START)
    d1 = date.fromisoformat(os.environ.get("PILOT_END") or DEFAULT_PILOT_END)
    return [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1) if (d0 + timedelta(days=i)).weekday() < 5]


def _state(conn) -> dict:
    snap = conn.execute("select at, equity, cash, positions from equity order by at desc limit 1").fetchone()
    at, equity, cash, positions = snap if snap else (None, START, START, {})
    equity, cash = float(equity), float(cash)
    last_tick = conn.execute("select max(at) from ticks where ok").fetchone()[0]
    spy_open = conn.execute("select spy_open from benchmark order by day limit 1").fetchone()
    spy_now = conn.execute("select spy from equity where spy is not null order by at desc limit 1").fetchone()
    spy_ret = learning.pct_change(spy_open[0] if spy_open else None, spy_now[0] if spy_now else None)
    points = [(a, float(e)) for a, e in _q(conn, "select at, equity from equity order by at")]
    done = _q(conn, "select ticker, pnl from trades where closed_at is not null and exit_reason <> 'entry not filled'")
    return {"snap_at": at, "equity": equity, "cash": cash, "positions": positions or {}, "last_tick": last_tick,
            "ret": (equity / START - 1) * 100, "points": points, "curve": _pair(charts.equity_chart(points, START),
            charts.equity_chart(points, START, width=360, height=200)),
            "completed": len(done), "done": done, "now": datetime.now(timezone.utc), "spy_ret": spy_ret}


def _finding(conn, st) -> str:
    rows = _q(conn, "select ticker, due_at from trades where closed_at is null order by due_at")
    open_rows = [{"ticker": t, "due": d, "value": float(st["positions"].get(t, {}).get("value", 0))} for t, d in rows]
    ideas = conn.execute("select count(*) from signals").fetchone()[0]
    reasons = _q(conn, "select decision_reason, count(*) from signals where decision='rejected' "
                       "group by 1 order by 2 desc, 1 limit 1")
    return charts.finding(open_rows, ideas, reasons, st["completed"])


def _week(conn, st) -> str:
    rows = _q(conn, "select ticker, opened_at, coalesce(closed_at, due_at), closed_at is not null, pnl, "
                    "qty * coalesce(entry_px, 0) from trades "
                    "where coalesce(exit_reason, '') <> 'entry not filled' order by opened_at")
    data = [{"ticker": t, "start": o, "end": e, "closed": c, "pnl": float(p) if c else None, "value": float(v or 0)}
            for t, o, e, c, p, v in rows]
    return (f'<div class="lg">{charts.week_chart(_days(), data, st["now"])}</div>'
            f'<div class="md">{charts.week_chart(_days(), data, st["now"], width=680)}</div>'
            f'<div class="sm">{charts.week_chart(_days(), data, st["now"], width=360, compact=True)}</div>')


def _pair(wide: str, narrow: str) -> str:
    """Server-drawn SVG cannot reflow, so the phone gets its own drawing at its own size."""
    return f'<div class="lg">{wide}</div><div class="sm">{narrow}</div>'


def _rules(conn, st, settings) -> list[dict]:
    cap = float(settings["position_cap_pct"])
    shares = {t: float(p["value"]) / st["equity"] * 100 for t, p in st["positions"].items() if st["equity"]}
    big = max(shares.items(), key=lambda kv: kv[1]) if shares else None
    over = [f"{t} is {v:.1f}% of the portfolio (cap {cap:g}%; the 10% rule). It is trimmed on the next tick."
            for t, v in shares.items() if v > cap]
    low = conn.execute("select min(cash) from equity").fetchone()[0]
    low = float(low) if low is not None else st["cash"]
    late = [r[0] for r in _q(conn, "select ticker from trades where closed_at is null and due_at < %s",
                             [st["now"] - timedelta(minutes=30)])]
    buys, linked = conn.execute(
        "select count(*), count(n.url) filter (where coalesce(n.url, '') <> '') from trades t "
        "join signals s on s.id = t.signal_id left join news n on n.id = s.news_id").fetchone()
    return [
        {"name": f"No stock above {cap:g}% of the portfolio", "ok": not over,
         "value": "; ".join(over) if over else (f"Largest: {big[0]} at {big[1]:.1f}%" if big else "No positions held")},
        {"name": "Cash never below zero", "ok": low >= 0, "value": f"Lowest cash {charts.money(low)}"},
        {"name": "Every position sold by its sell-by time", "ok": not late,
         "value": ("Open past their sell time: " + ", ".join(late)) if late else "None overdue"},
        {"name": "A news link on every buy", "ok": linked == buys,
         "value": f"{linked} of {buys} buys" if buys else "No buys yet"},
    ]


def _render(request, template, **ctx):
    ctx.setdefault("mail", os.environ.get("MAIL_ADDRESS", ""))
    days = _days()
    ctx.setdefault("scope", f"{days[0].day} {days[0]:%b} \u2013 {days[-1].day} {days[-1]:%b}" if days else "")
    return templates.TemplateResponse(request, template, ctx)


@app.get("/")
def home(request: Request):
    with db.connect() as conn:
        st = _state(conn)
        _, settings, _ = db.active_settings(conn)
        ideas = _q(conn, "select s.created_at, s.ticker, s.decision, s.decision_reason, n.url, n.headline "
                         "from signals s join news n on n.id = s.news_id order by s.created_at desc, s.id desc limit 6")
        total = conn.execute("select count(*) from signals").fetchone()[0]
        return _render(request, "home.html", active="home", st=st, finding=_finding(conn, st), week=_week(conn, st),
                       rules=_rules(conn, st, settings), ideas=ideas, ideas_total=total)


@app.get("/karthik")
def karthik(request: Request):
    with db.connect() as conn:
        st = _state(conn)
        _, settings, note = db.active_settings(conn)
        trades = _q(conn, """
            select t.opened_at, t.closed_at, t.ticker, t.qty, t.entry_px, t.exit_px, t.pnl, t.exit_reason, t.due_at,
                   s.reason, n.url, n.headline, s.source_key, s.trust, s.score
            from trades t join signals s on s.id = t.signal_id join news n on n.id = s.news_id
            order by t.closed_at is not null, t.opened_at desc""")
        rejected = _q(conn, """
            select s.created_at, s.ticker, s.score, s.decision_reason, n.url, n.headline
            from signals s join news n on n.id = s.news_id where s.decision = 'rejected'
            order by s.created_at desc, s.id desc limit 12""")
        reasons = _q(conn, "select decision_reason, count(*) from signals where decision='rejected' "
                           "group by 1 order by 2 desc, 1")
        versions = _q(conn, "select c.id, c.created_at, c.note, c.standing_note, c.settings, e.from_addr, e.subject "
                            "from config_versions c left join emails e on e.message_id = c.email_id order by c.id desc")
        emails = _q(conn, "select received_at, from_addr, subject, action from emails order by received_at desc limit 8")
        emails_total = conn.execute("select count(*) from emails").fetchone()[0]
        host = float(os.environ.get("HOSTING_USD_PER_DAY", "0") or 0)
        costs = [(d, float(u), host, float(u) + host) for d, u in _q(conn, """
            select (at at time zone 'Asia/Kolkata')::date d, sum(usd) from costs group by 1 order by 1 desc""")]
        sources = [(k, w, lo, trust(w, lo)) for k, w, lo in _q(conn, "select key, wins, losses from sources order by key")]
        return _render(request, "karthik.html", active="karthik", st=st, finding=_finding(conn, st),
                       week=_week(conn, st), trades=trades, rejected=rejected, reasons=reasons,
                       rejected_total=sum(c for _, c in reasons), versions=versions, settings=settings,
                       note=note, emails=emails, emails_total=emails_total, costs=costs, sources=sources)


@app.get("/family/{fid}")
def family(request: Request, fid: int):
    with db.connect() as conn:
        row = conn.execute("select id, name, share_pct from families where id = %s", [fid]).fetchone()
        if not row:
            raise HTTPException(404, "No such family")
        st = _state(conn)
        share = float(row[2]) / 100
        holdings = [(t, int(p["qty"]) * share, float(p["value"]) * share) for t, p in sorted(st["positions"].items())]
        pts = [(a, v * share) for a, v in st["points"]]
        curve = _pair(charts.equity_chart(pts, START * share), charts.equity_chart(pts, START * share, 360, 200))
        fams = _q(conn, "select id, name from families order by id")
        return _render(request, "family.html", active="family", st=st, fid=fid, name=row[1],
                       share_pct=float(row[2]), value=st["equity"] * share, start=START * share,
                       holdings=holdings, curve=curve, families=fams)


@app.get("/summary")
def summary(request: Request):
    with db.connect() as conn:
        st = _state(conn)
        _, settings, _ = db.active_settings(conn)
        pnl = sorted(st["done"], key=lambda r: float(r[1] or 0))
        rules = _rules(conn, st, settings)
        return _render(request, "summary.html", active="summary", st=st, finding=_finding(conn, st), rules=rules,
                       all_ok=all(r["ok"] for r in rules), best=pnl[-1] if pnl else None,
                       worst=pnl[0] if pnl else None)


@app.get("/health")
def health():
    body = {"ok": True}
    try:
        with db.connect() as conn:
            t = conn.execute("select max(at) from ticks where ok").fetchone()[0]
        body["last_ok_tick"] = t.isoformat() if t else None
    except Exception as e:
        body["db"] = f"failed: {type(e).__name__}"
    return body
