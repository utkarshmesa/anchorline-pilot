"""FastAPI app: read-only dashboard (3 views), POST /api/tick (bearer secret), /health.
The web process never calls the broker: live positions come from the tick's latest snapshot row."""
import hmac
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates

from app import db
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
templates.env.filters["usd"] = lambda v: f"${float(v or 0):,.2f}"
templates.env.filters["pct"] = lambda v: f"{float(v or 0):+.2f}%"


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


def _state(conn) -> dict:
    snap = conn.execute("select at, equity, cash, positions from equity order by at desc limit 1").fetchone()
    at, equity, cash, positions = snap if snap else (None, START, START, {})
    equity, cash = float(equity), float(cash)
    last_tick = conn.execute("select max(at) from ticks where ok").fetchone()[0]
    curve = [(a, float(e)) for a, e in _q(conn, "select at, equity from equity order by at")]
    done = _q(conn, "select ticker, pnl from trades where closed_at is not null and exit_reason <> 'entry not filled'")
    return {"snap_at": at, "equity": equity, "cash": cash, "positions": positions or {}, "last_tick": last_tick,
            "ret": (equity / START - 1) * 100, "curve": _svg(curve), "completed": len(done), "done": done}


def _svg(points, w=640, h=140) -> str:
    if len(points) < 2:
        return ""
    vals = [v for _, v in points]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    xy = " ".join(f"{i * w / (len(vals) - 1):.1f},{h - (v - lo) / span * (h - 10) - 5:.1f}" for i, v in enumerate(vals))
    return (f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Equity curve">'
            f'<polyline fill="none" stroke="currentColor" stroke-width="2" points="{xy}"/></svg>')


def _rules(conn, st, settings) -> list[str]:
    broken = []
    cap = float(settings["position_cap_pct"])
    for t, p in st["positions"].items():
        share = float(p["value"]) / st["equity"] * 100 if st["equity"] else 0
        if share > cap:
            broken.append(f"{t} is {share:.1f}% of the portfolio (cap {cap:g}%; the 10% rule). It is trimmed on the next tick.")
    if st["cash"] < 0:
        broken.append(f"Cash is negative ({st['cash']:,.2f}).")
    late = _q(conn, "select ticker from trades where closed_at is null and due_at < %s",
              [datetime.now(timezone.utc) - timedelta(minutes=30)])
    if late:
        broken.append("Open past their sell time: " + ", ".join(r[0] for r in late) + ".")
    return broken


def _render(request, template, **ctx):
    return templates.TemplateResponse(request, template, ctx)


@app.get("/")
def home(request: Request):
    with db.connect() as conn:
        return _render(request, "home.html", st=_state(conn))


@app.get("/karthik")
def karthik(request: Request):
    with db.connect() as conn:
        st = _state(conn)
        trades = _q(conn, """
            select t.opened_at, t.closed_at, t.ticker, t.qty, t.entry_px, t.exit_px, t.pnl, t.exit_reason, t.due_at,
                   s.reason, n.url, n.headline, s.source_key, s.trust, s.score
            from trades t join signals s on s.id = t.signal_id join news n on n.id = s.news_id
            order by t.opened_at desc""")
        rejected = _q(conn, """
            select s.created_at, s.ticker, s.score, s.decision_reason, n.url, n.headline
            from signals s join news n on n.id = s.news_id where s.decision = 'rejected'
            order by s.created_at desc limit 100""")
        versions = _q(conn, "select c.id, c.created_at, c.note, c.standing_note, c.settings, e.from_addr, e.subject "
                            "from config_versions c left join emails e on e.message_id = c.email_id order by c.id desc")
        emails = _q(conn, "select received_at, from_addr, subject, action from emails order by received_at desc limit 50")
        host = float(os.environ.get("HOSTING_USD_PER_DAY", "0") or 0)
        costs = [(d, float(u), host, float(u) + host) for d, u in _q(conn, """
            select (at at time zone 'Asia/Kolkata')::date d, sum(usd) from costs group by 1 order by 1 desc""")]
        sources = [(k, w, lo, trust(w, lo)) for k, w, lo in _q(conn, "select key, wins, losses from sources order by key")]
        return _render(request, "karthik.html", st=st, trades=trades, rejected=rejected, versions=versions,
                       emails=emails, costs=costs, sources=sources)


@app.get("/family/{fid}")
def family(request: Request, fid: int):
    with db.connect() as conn:
        row = conn.execute("select id, name, share_pct from families where id = %s", [fid]).fetchone()
        if not row:
            raise HTTPException(404, "No such family")
        st = _state(conn)
        share = float(row[2]) / 100
        holdings = [(t, int(p["qty"]) * share, float(p["value"]) * share) for t, p in sorted(st["positions"].items())]
        return _render(request, "family.html", st=st, name=row[1], share_pct=float(row[2]), value=st["equity"] * share,
                       start=START * share, holdings=holdings)


@app.get("/summary")
def summary(request: Request):
    with db.connect() as conn:
        st = _state(conn)
        _, settings, _ = db.active_settings(conn)
        pnl = sorted(st["done"], key=lambda r: float(r[1] or 0))
        return _render(request, "summary.html", st=st, broken=_rules(conn, st, settings),
                       best=pnl[-1] if pnl else None, worst=pnl[0] if pnl else None)


def _deep_checks() -> dict:
    """TEMPORARY (Task 1 deploy smoke): can this host reach IMAP, SMTP and the DB? Booleans only."""
    import imaplib
    import smtplib
    out = {}
    user, pw = os.environ.get("MAIL_ADDRESS", ""), os.environ.get("MAIL_APP_PASSWORD", "")
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=8)
        m.login(user, pw)
        m.logout()
        out["imap"] = True
    except Exception as e:
        out["imap"] = f"failed: {type(e).__name__}"
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=8) as s:
            s.login(user, pw)
        out["smtp"] = True
    except Exception as e:
        out["smtp"] = f"failed: {type(e).__name__}"
    try:
        with db.connect() as c:
            out["db"] = c.execute("select 1").fetchone()[0] == 1
    except Exception as e:
        out["db"] = f"failed: {type(e).__name__}"
    return out


@app.get("/health")
def health(request: Request, deep: int = 0):
    body = {"ok": True}
    try:
        with db.connect() as conn:
            t = conn.execute("select max(at) from ticks where ok").fetchone()[0]
        body["last_ok_tick"] = t.isoformat() if t else None
    except Exception as e:
        body["db"] = f"failed: {type(e).__name__}"
    if deep and _authorised(request):
        body["checks"] = _deep_checks()
    return body
