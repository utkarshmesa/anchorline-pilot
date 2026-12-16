"""Pure risk logic. No I/O."""
import math
from dataclasses import dataclass, field

from app.config import MAX_UP_FROM_PREV_CLOSE_PCT, MIN_PREV_DOLLAR_VOLUME, MIN_PRICE


@dataclass
class Account:
    equity: float
    cash: float
    open_buy_notional: float
    positions: dict[str, float] = field(default_factory=dict)  # ticker -> market value
    day_start_equity: float = 0.0


@dataclass
class Candidate:
    ticker: str
    price: float
    prev_close: float
    prev_dollar_volume: float
    score: float
    direction: str
    sector: str
    has_news_url: bool
    conflicts_with_note: bool


def quick_reject(ticker: str, sector: str, direction: str, score: float, has_news_url: bool,
                 conflicts_with_note: bool, s: dict) -> str | None:
    """The checks that need no market data, so the tick can skip broker calls for them."""
    if not has_news_url:
        return "no news URL"
    if s["entries_paused"]:
        return "entries paused by Karthik"
    if direction != "positive":
        return f"direction {direction}, long only"
    if score < s["min_score"]:
        return f"score {score:.3f} below min {s['min_score']}"
    if ticker in s["excluded_tickers"]:
        return f"{ticker} excluded"
    if sector in s["excluded_sectors"]:
        return f"sector {sector} excluded"
    if conflicts_with_note:
        return "conflicts with standing note"
    return None


def check_entry(c: Candidate, a: Account, s: dict, opened_today: int, traded_today: set[str]) -> tuple[bool, str]:
    why = quick_reject(c.ticker, c.sector, c.direction, c.score, c.has_news_url, c.conflicts_with_note, s)
    if why:
        return False, why
    if c.price < MIN_PRICE:
        return False, f"price {c.price} below ${MIN_PRICE:g}"
    if c.prev_dollar_volume < MIN_PREV_DOLLAR_VOLUME:
        return False, "previous-day dollar volume below $10M"
    if c.prev_close > 0 and (c.price / c.prev_close - 1) * 100 > MAX_UP_FROM_PREV_CLOSE_PCT:
        return False, f"already moved >{MAX_UP_FROM_PREV_CLOSE_PCT:g}% from previous close"
    if c.ticker in traded_today:
        return False, f"{c.ticker} already traded today"
    if c.ticker in a.positions:
        return False, f"already holding {c.ticker}"
    if opened_today >= s["max_new_trades_per_day"]:
        return False, "daily new-trade limit reached"
    if a.equity <= a.day_start_equity * (1 - s["daily_loss_halt_pct"] / 100):
        return False, "daily loss halt"
    return True, "ok"


def size_entry(price: float, ticker: str, a: Account, s: dict) -> int:
    if price <= 0:
        return 0
    entry = a.equity * s["entry_size_pct"] / 100
    cap_room = a.equity * s["position_cap_pct"] / 100 - a.positions.get(ticker, 0.0)
    cash_room = a.cash - a.equity * s["cash_reserve_pct"] / 100 - a.open_buy_notional
    return max(0, math.floor(min(entry, cap_room, cash_room) / price))


def trims(positions_qty_px: dict[str, tuple[int, float]], equity: float, s: dict) -> dict[str, int]:
    out = {}
    cap = equity * s["position_cap_pct"] / 100
    target = equity * s["entry_size_pct"] / 100
    for ticker, (qty, px) in positions_qty_px.items():
        if px > 0 and qty * px > cap:
            sell = qty - math.floor(target / px)
            if sell > 0:
                out[ticker] = min(sell, qty)
    return out


def bracket_prices(price: float, s: dict) -> tuple[float, float]:
    return (round(price * (1 - s["stop_loss_pct"] / 100), 2), round(price * (1 + s["take_profit_pct"] / 100), 2))
