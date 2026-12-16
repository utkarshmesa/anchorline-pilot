"""Alpaca wrapper. PAPER ONLY: the client is always built with paper=True and checked before use."""
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from alpaca.common.exceptions import APIError
from alpaca.trading.enums import AssetClass, AssetStatus, OrderClass, OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.requests import (GetAssetsRequest, GetCalendarRequest, GetOrdersRequest, LimitOrderRequest,
                                     MarketOrderRequest,
                                     StopLossRequest, TakeProfitRequest)

ET = ZoneInfo("America/New_York")


class Broker:
    def __init__(self, trading, data, sleep=time.sleep):
        self.trading = trading
        self.data = data
        self.sleep = sleep

    @classmethod
    def from_env(cls) -> "Broker":
        from alpaca.data.historical import StockHistoricalDataClient
        from alpaca.trading.client import TradingClient
        key, secret = os.environ["ALPACA_KEY"], os.environ["ALPACA_SECRET"]
        b = cls(TradingClient(key, secret, paper=True), StockHistoricalDataClient(key, secret))
        b.assert_paper()
        return b

    # --- safety ---
    def assert_paper(self) -> None:
        base = getattr(self.trading, "_base_url", "")
        if "paper-api" not in str(getattr(base, "value", base)):
            raise RuntimeError("refusing to run: Alpaca client is not the paper endpoint")

    def configure_no_margin(self) -> None:
        cfg = self.trading.get_account_configurations()
        cfg.max_margin_multiplier = "1"
        cfg.no_shorting = True
        self.trading.set_account_configurations(cfg)
        back = self.trading.get_account_configurations()
        if str(back.max_margin_multiplier) != "1" or back.no_shorting is not True:
            raise RuntimeError("could not set no-margin / no-shorting on the paper account")

    # --- time ---
    def clock(self) -> tuple[datetime, bool]:
        c = self.trading.get_clock()
        return c.timestamp, bool(c.is_open)

    def trading_days(self, start: date, end: date) -> list[date]:
        return [c.date for c in self.trading.get_calendar(GetCalendarRequest(start=start, end=end))]

    # --- state ---
    def account(self) -> tuple[float, float]:
        a = self.trading.get_account()
        return float(a.equity), float(a.cash)

    def positions(self) -> dict[str, tuple[int, float, float]]:
        return {p.symbol: (int(float(p.qty)), float(p.current_price), float(p.market_value))
                for p in self.trading.get_all_positions()}

    def _open_orders(self, ticker: str | None = None) -> list:
        req = GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[ticker] if ticker else None)
        return list(self.trading.get_orders(req))

    def open_buy_notional(self) -> float:
        total = 0.0
        for o in self._open_orders():
            if str(o.side).split(".")[-1].lower() == "buy":
                px = float(o.limit_price) if o.limit_price else self.quote(o.symbol)
                total += float(o.qty) * px
        return total

    # --- market data ---
    def tradable_assets(self) -> dict[str, str]:
        req = GetAssetsRequest(status=AssetStatus.ACTIVE, asset_class=AssetClass.US_EQUITY)
        return {a.symbol: a.name or "" for a in self.trading.get_all_assets(req) if a.tradable}

    def quote(self, ticker: str) -> float:
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockLatestTradeRequest
        r = self.data.get_stock_latest_trade(StockLatestTradeRequest(symbol_or_symbols=ticker, feed=DataFeed.IEX))
        return float(r[ticker].price)

    def day_open(self, ticker: str, day: date) -> float | None:
        """The opening price of one trading day (SIP daily bar), or None if it is not available yet."""
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame
        start = datetime(day.year, day.month, day.day, tzinfo=ET).astimezone(timezone.utc)
        req = StockBarsRequest(symbol_or_symbols=ticker, timeframe=TimeFrame.Day, feed=DataFeed.SIP,
                               start=start, end=min(start + timedelta(days=1), datetime.now(timezone.utc) - timedelta(minutes=16)))
        for b in self.data.get_stock_bars(req).data.get(ticker, []):
            if b.timestamp.astimezone(ET).date() == day and getattr(b, "open", None):
                return float(b.open)
        return None

    def prev_day(self, ticker: str) -> tuple[float, float]:
        """Previous completed daily bar (SIP feed; free plan allows SIP data older than 15 min)."""
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame
        today = datetime.now(ET).date()
        req = StockBarsRequest(symbol_or_symbols=ticker, timeframe=TimeFrame.Day, feed=DataFeed.SIP,
                               start=datetime.now(timezone.utc) - timedelta(days=10),
                               end=datetime.now(timezone.utc) - timedelta(minutes=16))
        bars = [b for b in self.data.get_stock_bars(req).data.get(ticker, []) if b.timestamp.astimezone(ET).date() < today]
        if not bars:
            return 0.0, 0.0
        b = bars[-1]
        return float(b.close), float(b.close) * float(b.volume)

    # --- orders ---
    def enter(self, signal_id: int, ticker: str, qty: int, stop: float, tp: float) -> str | None:
        cid = f"sig-{signal_id}"
        req = MarketOrderRequest(symbol=ticker, qty=qty, side=OrderSide.BUY, time_in_force=TimeInForce.GTC,
                                 order_class=OrderClass.BRACKET, client_order_id=cid,
                                 take_profit=TakeProfitRequest(limit_price=tp), stop_loss=StopLossRequest(stop_price=stop))
        try:
            return str(self.trading.submit_order(req).id)
        except APIError:
            try:  # duplicate client id (repeat tick) -> return the existing order
                return str(self.trading.get_order_by_client_id(cid).id)
            except APIError:
                return None

    def exit(self, ticker: str, qty: int | None = None) -> bool:
        """Cancel the symbol's open orders (bracket legs hold the shares), then sell at market."""
        try:
            for o in self._open_orders(ticker):
                try:  # bracket legs are OCO: cancelling one also cancels its sibling, which then errors
                    self.trading.cancel_order_by_id(o.id)
                except APIError:
                    pass
            for _ in range(20):
                if not self._open_orders(ticker):
                    break
                self.sleep(0.5)
            if qty is None:
                self.trading.close_position(ticker)
            else:
                self.trading.submit_order(MarketOrderRequest(symbol=ticker, qty=qty, side=OrderSide.SELL,
                                                             time_in_force=TimeInForce.DAY))
            return True
        except APIError:
            return False

    def protect(self, ticker: str, qty: int, stop: float, tp: float) -> bool:
        """Re-attach a stop-loss + take-profit (OCO) to shares left after a trim."""
        if qty <= 0:
            return True
        req = LimitOrderRequest(symbol=ticker, qty=qty, side=OrderSide.SELL, time_in_force=TimeInForce.GTC,
                                order_class=OrderClass.OCO, limit_price=tp,
                                take_profit=TakeProfitRequest(limit_price=tp), stop_loss=StopLossRequest(stop_price=stop))
        try:
            self.trading.submit_order(req)
            return True
        except APIError:
            return False

    def fill_price(self, order_id: str) -> float | None:
        o = self.trading.get_order_by_id(order_id)
        return float(o.filled_avg_price) if o.filled_avg_price else None

    def last_exit_fill(self, ticker: str, since: datetime) -> tuple[float, str] | None:
        req = GetOrdersRequest(status=QueryOrderStatus.CLOSED, symbols=[ticker], after=since, nested=True)
        fills = []
        for o in self.trading.get_orders(req):
            for x in [o, *(o.legs or [])]:
                if str(x.side).split(".")[-1].lower() == "sell" and x.filled_avg_price and x.filled_at:
                    fills.append(x)
        if not fills:
            return None
        x = max(fills, key=lambda f: f.filled_at)
        kind = str(x.order_type).split(".")[-1].lower()
        reason = "stop" if kind.startswith("stop") or kind == "trailing_stop" else "take_profit" if kind == "limit" else "sell"
        return float(x.filled_avg_price), reason


def _smoke() -> None:
    """Manual paper check (market hours only): buy 1 SPY with a bracket, then exit it."""
    b = Broker.from_env()
    px = b.quote("SPY")
    oid = b.enter(int(time.time()), "SPY", 1, round(px * 0.97, 2), round(px * 1.06, 2))
    print("entry order", oid)
    time.sleep(3)
    print("exit placed", b.exit("SPY"))


if __name__ == "__main__" and "--smoke" in sys.argv:
    _smoke()
