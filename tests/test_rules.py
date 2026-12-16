import pytest

from app.config import DEFAULTS
from app.rules import Account, Candidate, bracket_prices, check_entry, size_entry, trims

S = dict(DEFAULTS)


def acct(**kw):
    base = dict(equity=100_000, cash=100_000, open_buy_notional=0, positions={}, day_start_equity=100_000)
    base.update(kw)
    return Account(**base)


def cand(**kw):
    base = dict(ticker="AAPL", price=100, prev_close=99, prev_dollar_volume=50_000_000, score=0.5,
                direction="positive", sector="Technology", has_news_url=True, conflicts_with_note=False)
    base.update(kw)
    return Candidate(**base)


def test_size_respects_cap_with_existing_holding():
    a = acct(positions={"AAPL": 6_000})
    assert size_entry(100, "AAPL", a, {**S, "position_cap_pct": 10}) == 40


def test_size_respects_cash_not_buying_power():
    a = acct(cash=9_000, open_buy_notional=2_000)
    assert size_entry(100, "AAPL", a, S) == 20


def test_size_zero_when_no_cash():
    assert size_entry(100, "AAPL", acct(cash=0), S) == 0


def test_entry_ok_on_clean_candidate():
    assert check_entry(cand(), acct(), S, 0, set()) == (True, "ok")


@pytest.mark.parametrize("c_kw,s_kw,a_kw,opened,traded,keyword", [
    ({"has_news_url": False}, {}, {}, 0, set(), "news"),
    ({}, {"entries_paused": True}, {}, 0, set(), "paused"),
    ({"direction": "neutral"}, {}, {}, 0, set(), "direction"),
    ({"score": 0.1}, {}, {}, 0, set(), "score"),
    ({}, {"excluded_tickers": ["AAPL"]}, {}, 0, set(), "excluded"),
    ({}, {"excluded_sectors": ["Technology"]}, {}, 0, set(), "excluded"),
    ({"conflicts_with_note": True}, {}, {}, 0, set(), "note"),
    ({"price": 4, "prev_close": 4}, {}, {}, 0, set(), "price"),
    ({"prev_dollar_volume": 1_000_000}, {}, {}, 0, set(), "volume"),
    ({"price": 107, "prev_close": 100}, {}, {}, 0, set(), "moved"),
    ({}, {}, {}, 0, {"AAPL"}, "already"),
    ({}, {}, {"positions": {"AAPL": 1_000}}, 0, set(), "holding"),
    ({}, {}, {}, 6, set(), "limit"),
    ({}, {}, {"equity": 96_900}, 0, set(), "halt"),
])
def test_each_reject_reason(c_kw, s_kw, a_kw, opened, traded, keyword):
    ok, reason = check_entry(cand(**c_kw), acct(**a_kw), {**S, **s_kw}, opened, traded)
    assert ok is False and keyword in reason


def test_trim_above_cap():
    assert trims({"AAPL": (120, 100.0)}, 100_000, {**S, "position_cap_pct": 10, "entry_size_pct": 8}) == {"AAPL": 40}


def test_no_trim_at_or_below_cap():
    assert trims({"AAPL": (100, 100.0)}, 100_000, S) == {}


def test_bracket_prices():
    assert bracket_prices(50, {**S, "stop_loss_pct": 3, "take_profit_pct": 6}) == (48.50, 53.00)
