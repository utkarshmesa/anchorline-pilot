"""Fakes at the alpaca-client level, so the real Broker logic runs in tests."""
import itertools
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS

from alpaca.common.exceptions import APIError
from alpaca.common.enums import BaseURL

from app.broker import Broker

_ids = itertools.count(1)


class FakeTrading:
    def __init__(self, cash=100_000.0, prices=None):
        self._base_url = BaseURL.TRADING_PAPER
        self.cash = cash
        self.prices = prices or {}
        self.pos = {}            # ticker -> qty
        self.orders = {}         # id -> NS(order)
        self.reject_sells = 0
        self.config = NS(max_margin_multiplier="4", no_shorting=False)
        self.clock = NS(timestamp=datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc), is_open=True)
        self.days = [date(2026, 12, d) for d in (14, 15, 16, 17, 18)]
        self.assets = {}

    def _order(self, **kw):
        base = dict(id=str(next(_ids)), legs=None, filled_avg_price=None, filled_at=None, client_order_id=None,
                    limit_price=None, stop_price=None, parent=None)
        o = NS(**{**base, **kw})
        self.orders[o.id] = o
        return o

    def open_orders(self, ticker=None):
        return [o for o in self.orders.values() if o.status in ("new", "held") and (ticker is None or o.symbol == ticker)]

    def fill_leg(self, ticker, kind, px):
        """Simulate the broker filling a stop or take-profit leg."""
        for o in self.open_orders(ticker):
            if o.order_type == kind:
                o.status, o.filled_avg_price, o.filled_at = "filled", px, self.clock.timestamp
                self.cash += px * self.pos.pop(ticker)
            else:
                o.status = "canceled"

    # --- alpaca TradingClient surface ---
    def get_account(self):
        eq = self.cash + sum(q * self.prices[t] for t, q in self.pos.items())
        return NS(equity=str(eq), cash=str(self.cash))

    def get_account_configurations(self):
        return NS(**vars(self.config))

    def set_account_configurations(self, cfg):
        self.config = NS(max_margin_multiplier=cfg.max_margin_multiplier, no_shorting=cfg.no_shorting)
        return self.config

    def get_clock(self):
        return self.clock

    def get_calendar(self, filters=None):
        return [NS(date=d) for d in self.days if filters.start <= d <= filters.end]

    def get_all_positions(self):
        return [NS(symbol=t, qty=str(q), current_price=str(self.prices[t]), market_value=str(q * self.prices[t]))
                for t, q in self.pos.items()]

    def get_all_assets(self, filter=None):
        return [NS(symbol=s, name=n, tradable=True) for s, n in self.assets.items()]

    def get_orders(self, filter=None):
        status = getattr(getattr(filter, "status", None), "value", "")
        syms = getattr(filter, "symbols", None)
        rows = [o for o in self.orders.values() if not syms or o.symbol in syms]
        if status == "open":
            rows = [o for o in rows if o.status in ("new", "held")]
        elif status == "closed":
            rows = [o for o in rows if o.status in ("filled", "canceled", "rejected")]
        return rows

    def get_order_by_id(self, oid, filter=None):
        return self.orders[oid]

    def get_order_by_client_id(self, cid):
        for o in self.orders.values():
            if o.client_order_id == cid:
                return o
        raise APIError('{"code":40410000,"message":"order not found"}')

    def cancel_order_by_id(self, oid):
        o = self.orders[oid]
        if o.status not in ("new", "held"):
            raise APIError('{"code":42210000,"message":"order is not cancelable"}')
        for x in self.orders.values():   # OCO: the sibling leg goes too
            if x.symbol == o.symbol and x.side == "sell" and x.status in ("new", "held") and x.parent == o.parent:
                x.status = "canceled"

    def submit_order(self, req):
        side = str(req.side).split(".")[-1].lower()
        t, qty = req.symbol, int(req.qty)
        if side == "buy":
            if req.client_order_id and any(o.client_order_id == req.client_order_id for o in self.orders.values()):
                raise APIError('{"code":40010001,"message":"client_order_id must be unique"}')
            px = self.prices[t]
            o = self._order(symbol=t, qty=qty, side="buy", order_type="market", status="filled")
            o.client_order_id, o.filled_avg_price, o.filled_at = req.client_order_id, px, self.clock.timestamp
            self.cash -= px * qty
            self.pos[t] = self.pos.get(t, 0) + qty
            if req.stop_loss:
                self._order(symbol=t, qty=qty, side="sell", order_type="stop", status="held",
                            stop_price=req.stop_loss.stop_price, parent=o.id)
                self._order(symbol=t, qty=qty, side="sell", order_type="limit", status="new",
                            limit_price=req.take_profit.limit_price, parent=o.id)
            return o
        if str(getattr(req, "order_class", "")).lower().endswith("oco"):
            held = sum(x.qty for x in self.open_orders(t) if x.side == "sell")
            if qty > self.pos.get(t, 0) - held:
                raise APIError('{"code":40310000,"message":"insufficient qty available for order"}')
            pid = f"oco-{next(_ids)}"
            self._order(symbol=t, qty=qty, side="sell", order_type="limit", status="new",
                        limit_price=req.take_profit.limit_price, parent=pid)
            return self._order(symbol=t, qty=qty, side="sell", order_type="stop", status="held",
                               stop_price=req.stop_loss.stop_price, parent=pid)
        return self._sell(t, qty)

    def close_position(self, t, close_options=None):
        if t not in self.pos:
            raise APIError('{"code":40410000,"message":"position not found"}')
        return self._sell(t, self.pos[t])

    def _sell(self, t, qty):
        if self.reject_sells:
            self.reject_sells -= 1
            raise APIError('{"code":40310000,"message":"rejected"}')
        held = sum(o.qty for o in self.open_orders(t) if o.side == "sell")
        if qty > self.pos.get(t, 0) - held:
            raise APIError('{"code":40310000,"message":"insufficient qty available for order"}')
        px = self.prices[t]
        o = self._order(symbol=t, qty=qty, side="sell", order_type="market", status="filled")
        o.filled_avg_price, o.filled_at = px, self.clock.timestamp
        self.cash += px * qty
        self.pos[t] -= qty
        if self.pos[t] == 0:
            del self.pos[t]
        return o


class FakeData:
    def __init__(self, trading: FakeTrading, prev=None):
        self.trading = trading
        self.prev = prev or {}   # ticker -> (prev_close, prev_volume_shares)
        self.opens = {}          # ticker -> {date: day open}

    def get_stock_latest_trade(self, req):
        t = req.symbol_or_symbols
        return {t: NS(price=self.trading.prices[t])}

    def get_stock_bars(self, req):
        t = req.symbol_or_symbols
        if t in self.opens:
            return NS(data={t: [NS(timestamp=datetime(d.year, d.month, d.day, 14, 30, tzinfo=timezone.utc), open=o,
                                   close=o, volume=1) for d, o in sorted(self.opens[t].items())]})
        close, vol = self.prev.get(t, (self.trading.prices.get(t, 0), 1_000_000))
        bar = NS(timestamp=datetime(2026, 12, 1, 5, tzinfo=timezone.utc), close=close, volume=vol)
        return NS(data={t: [bar]})


def FakeBroker(cash=100_000.0, prices=None, prev=None) -> Broker:
    t = FakeTrading(cash, prices)
    b = Broker(t, FakeData(t, prev), sleep=lambda s: None)
    b.fake = t
    b.fake_data = b.data
    return b
