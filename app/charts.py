"""Server-rendered SVG charts and the finding line. Pure: no I/O, no clock (callers pass `now`)."""
import math
from datetime import date, datetime, time, timedelta
from html import escape
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
OPEN, CLOSE = time(9, 30), time(16, 0)
SESSION_MIN = 390


def money(v: float, dp: int = 2, sign: bool = False) -> str:
    s = f"{abs(v):,.{dp}f}"
    return (("+" if v >= 0 else "−") if sign else ("−" if v < 0 else "")) + "$" + s


def nice_ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    """Round, even steps from at or below `lo` to the first tick above `hi`."""
    if hi - lo < 1e-9:
        lo, hi = lo - max(abs(lo) * 0.001, 1), hi + max(abs(hi) * 0.001, 1)
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    ticks, v = [], start
    while True:
        ticks.append(round(v, 6))
        if v > hi:
            return ticks
        v += step


class Week:
    """Maps a datetime onto trading time across the pilot's days (09:30-16:00 ET each)."""

    def __init__(self, days: list[date], x0: float, width: float):
        self.days, self.x0 = list(days), x0
        self.day_w = width / max(len(self.days), 1)

    def x(self, t: datetime) -> float:
        t = t.astimezone(ET)
        if not self.days:
            return self.x0
        if t.date() < self.days[0]:
            return self.x0
        if t.date() > self.days[-1]:
            return self.x0 + self.day_w * len(self.days)
        idx = sum(1 for d in self.days if d < t.date())
        if t.date() not in self.days:          # a holiday or weekend: the start of the next trading day
            return self.x0 + self.day_w * idx
        mins = (t.hour * 60 + t.minute) - (OPEN.hour * 60 + OPEN.minute)
        frac = min(max(mins / SESSION_MIN, 0), 1)
        return self.x0 + self.day_w * (idx + frac)


LINE_COLOURS = ("#0039a6", "#00803a", "#8e2a8a", "#00738c", "#c45200", "#6d5a3c")


def ticker_colour(ticker: str) -> str:
    """Each ticker keeps one line colour on every page (white text on it stays at 4.5:1 or better)."""
    return LINE_COLOURS[sum(map(ord, str(ticker).upper())) % len(LINE_COLOURS)]


def bullet(ticker: str, cx: float, cy: float, r: float = 15) -> str:
    tk = escape(str(ticker))
    return (f'<circle class="bullet" fill="{ticker_colour(ticker)}" cx="{cx:.1f}" cy="{cy:.1f}" r="{r}"/>'
            f'<text class="bullet-tk" x="{cx:.1f}" y="{cy + 3.5:.1f}" text-anchor="middle">{tk}</text>')


def week_chart(days: list[date], rows: list[dict], now: datetime, width: int = 960,
               compact: bool = False) -> str:
    """The pilot week as a line map: each trade a coloured line from its buy stop to its sell stop;
    an open trade runs solid to now, then dashed to a square terminus at its sell-by."""
    lane, top, pitch = (40, 40, 44) if compact else (56, 44, 48)
    w = Week(days, lane, width - lane - (10 if compact else 120))
    h = top + max(len(rows), 1) * pitch - 6
    vals = [float(r["value"]) for r in rows if r.get("value")]
    vmax = max(vals) if vals else 0

    def weight(row):  # one fixed ramp: line weight follows position size
        return round(4 + 6 * float(row["value"]) / vmax, 1) if vmax and row.get("value") else 6

    out = [f'<svg class="week" viewBox="0 0 {width} {h}" role="img" aria-label="Trades across the pilot week">']
    for i, d in enumerate(days):
        x = lane + i * w.day_w
        out.append(f'<line class="day" x1="{x:.1f}" x2="{x:.1f}" y1="24" y2="{h}"/>')
        out.append(f'<text class="tick" x="{x + 6:.1f}" y="16">{d:%a}{"" if compact else f" {d.day}"}</text>')
    x_end = lane + len(days) * w.day_w
    out.append(f'<line class="day" x1="{x_end:.1f}" x2="{x_end:.1f}" y1="24" y2="{h}"/>')
    if days and days[0] <= now.astimezone(ET).date() <= days[-1]:  # under the lines and labels
        xn = w.x(now)
        out.append(f'<line class="now" x1="{xn:.1f}" x2="{xn:.1f}" y1="24" y2="{h}"/>')
    for r, row in enumerate(rows):
        y = top + r * pitch
        col, sw = ticker_colour(row["ticker"]), weight(row)
        out.append(bullet(row["ticker"], 17 if compact else 18, y, 16 if compact else 17))
        x1 = w.x(row["start"])
        if row.get("closed"):
            x2 = max(w.x(row["end"]), x1 + 2)
            out.append(f'<line class="bar closed" x1="{x1:.1f}" x2="{x2:.1f}" y1="{y}" y2="{y}" stroke="{col}" '
                       f'stroke-width="{sw}"/>')
            out.append(f'<circle class="stop" cx="{x1:.1f}" cy="{y}" r="6"/><circle class="stop" cx="{x2:.1f}" cy="{y}" r="6"/>')
            if row.get("pnl") is not None and not compact:
                loss = ' style="fill:var(--loss)"' if row["pnl"] < 0 else ""
                out.append(f'<text class="end"{loss} x="{x2 + 14:.1f}" y="{y + 5}">{money(row["pnl"], sign=True)}</text>')
        else:
            xn, xd = max(w.x(now), x1 + 2), w.x(row["end"])
            out.append(f'<line class="bar open" x1="{x1:.1f}" x2="{xn:.1f}" y1="{y}" y2="{y}" stroke="{col}" '
                       f'stroke-width="{sw}"/>')
            if xd > xn:
                out.append(f'<line class="bar plan" x1="{xn:.1f}" x2="{xd:.1f}" y1="{y}" y2="{y}" stroke="{col}"/>')
            out.append(f'<circle class="stop" cx="{x1:.1f}" cy="{y}" r="6"/>')
            xt = max(xd, xn)
            out.append(f'<rect class="term" x="{xt - 7:.1f}" y="{y - 7}" width="14" height="14"/>')
            if not compact:
                out.append(f'<text class="end" x="{xt + 14:.1f}" y="{y + 5}">'
                           f'sells by {row["end"].astimezone(ET):%a %H:%M}</text>')
    out.append("</svg>")
    return "".join(out)


def _x_labels(t0: datetime, t1: datetime) -> list[datetime]:
    span_h = (t1 - t0).total_seconds() / 3600
    if span_h > 30:  # one label per day, at noon ET, so each day is named once
        d, last, out = t0.astimezone(ET).date(), t1.astimezone(ET).date(), []
        while d <= last:
            noon = datetime.combine(d, time(12), tzinfo=ET)
            if t0 <= noon <= t1 or d in (t0.astimezone(ET).date(), last):
                out.append(min(max(noon, t0), t1))
            d += timedelta(days=1)
        return out
    step = next((s for s in (1, 2, 3, 6, 12, 24) if span_h / s <= 6), 24)
    a = t0.astimezone(ET).replace(minute=0, second=0, microsecond=0)
    if step == 24:
        a = a.replace(hour=0)
    while a < t0 or (step < 24 and a.hour % step):
        a += timedelta(hours=1)
    out = []
    while a <= t1:
        out.append(a)
        a += timedelta(hours=step)
    return out


def equity_chart(points: list[tuple[datetime, float]], start: float, width: int = 720, height: int = 210) -> str:
    """Equity over time, one 2px line, a dashed reference at the starting value, round ticks on the left."""
    lane, top, bottom = (76 if width > 480 else 64), 10, 26
    vals = [v for _, v in points] + [start]
    ticks = nice_ticks(min(vals), max(vals))
    lo, hi = ticks[0], ticks[-1]
    ph = height - top - bottom

    def y(v):
        return top + (hi - v) / (hi - lo) * ph

    out = [f'<svg class="equity" viewBox="0 0 {width} {height}" role="img" aria-label="Portfolio value over time">']
    for t in ticks:
        out.append(f'<line class="grid" x1="{lane}" x2="{width}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>')
        out.append(f'<text class="tick" x="{lane - 10}" y="{y(t) + 4:.1f}" text-anchor="end">{money(t, 0)}</text>')
    out.append(f'<line class="ref" x1="{lane}" x2="{width}" y1="{y(start):.1f}" y2="{y(start):.1f}"/>')
    if len(points) >= 2:
        t0, t1 = points[0][0], points[-1][0]
        span = (t1 - t0).total_seconds() or 1

        def x(t):
            return lane + (t - t0).total_seconds() / span * (width - lane - 8)

        xy = " ".join(f"{x(t):.1f},{y(v):.1f}" for t, v in points)
        out.append(f'<polyline class="line" points="{xy}"/>')
        fmt = "%a %d" if (t1 - t0) > timedelta(hours=30) else "%H:%M"
        for t in _x_labels(t0, t1):
            xt = x(t)
            anchor = "start" if xt - lane < 30 else ("end" if width - xt < 38 else "middle")
            out.append(f'<text class="tick" x="{xt:.1f}" y="{height - 6}" text-anchor="{anchor}">'
                       f'{t.astimezone(ET):{fmt}}</text>')
    out.append("</svg>")
    return "".join(out)


def finding(open_rows: list[dict], ideas: int, reasons: list[tuple[str, int]], completed: int = 0) -> str:
    """The one line under each title: what the data says right now."""
    if open_rows:
        n, total = len(open_rows), sum(r["value"] for r in open_rows)
        nxt = min(open_rows, key=lambda r: r["due"])
        noun = "position" if n == 1 else "positions"
        return (f"{n} open {noun} worth {money(total, 0)}; "
                f"{nxt['ticker']} sells by {nxt['due'].astimezone(ET):%a %H:%M} ET.")
    if completed:
        return f"No open positions; {completed} of 20 trades completed so far."
    if not ideas:
        return "No buys yet: no news has been checked yet."
    top = f"; the most common reason was “{reasons[0][0]}” ({reasons[0][1]})" if reasons else ""
    return f"No buys yet: {ideas} ideas checked{top}."
