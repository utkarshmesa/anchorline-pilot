import pytest

from app.broker import Broker
from tests.fakes import FakeBroker


def test_exit_cancels_legs_first():
    b = FakeBroker(prices={"ACME": 50.0})
    b.enter(1, "ACME", 10, 48.5, 53.0)
    assert len(b.fake.open_orders("ACME")) == 2
    assert b.exit("ACME") is True
    assert b.fake.open_orders("ACME") == [] and "ACME" not in b.fake.pos
    assert any(o.side == "sell" and o.status == "filled" for o in b.fake.orders.values())


def test_exit_retry_after_reject():
    b = FakeBroker(prices={"ACME": 50.0})
    b.enter(1, "ACME", 10, 48.5, 53.0)
    b.fake.reject_sells = 1
    assert b.exit("ACME") is False
    assert b.exit("ACME") is True and "ACME" not in b.fake.pos


def test_partial_exit_trims_qty():
    b = FakeBroker(prices={"ACME": 50.0})
    b.enter(1, "ACME", 10, 48.5, 53.0)
    assert b.exit("ACME", 4) is True and b.fake.pos["ACME"] == 6


def test_enter_idempotent():
    b = FakeBroker(prices={"ACME": 50.0})
    first = b.enter(7, "ACME", 10, 48.5, 53.0)
    second = b.enter(7, "ACME", 10, 48.5, 53.0)
    assert first == second
    assert len([o for o in b.fake.orders.values() if o.side == "buy"]) == 1


def test_last_exit_fill_reports_stop():
    b = FakeBroker(prices={"ACME": 50.0})
    b.enter(1, "ACME", 10, 48.5, 53.0)
    since = b.fake.clock.timestamp
    b.fake.fill_leg("ACME", "stop", 48.5)
    assert b.last_exit_fill("ACME", since) == (48.5, "stop")


def test_configure_no_margin_applies_and_reads_back():
    b = FakeBroker()
    b.configure_no_margin()
    assert b.fake.config.max_margin_multiplier == "1" and b.fake.config.no_shorting is True


def test_assert_paper_refuses_live_url():
    b = FakeBroker()
    b.assert_paper()
    b.fake._base_url = "https://api.alpaca.markets"
    with pytest.raises(RuntimeError):
        b.assert_paper()


def test_account_and_positions():
    b = FakeBroker(prices={"ACME": 50.0})
    b.enter(1, "ACME", 10, 48.5, 53.0)
    eq, cash = b.account()
    assert eq == 100_000 and cash == 99_500
    assert b.positions() == {"ACME": (10, 50.0, 500.0)}


def test_exit_survives_oco_sibling_already_cancelled():
    """Real Alpaca: cancelling one bracket leg cancels its sibling; cancelling that sibling then errors."""
    b = FakeBroker(prices={"ACME": 50.0})
    b.enter(1, "ACME", 10, 48.5, 53.0)
    assert b.exit("ACME") is True and "ACME" not in b.fake.pos


def test_protect_places_oco_for_remaining_shares():
    b = FakeBroker(prices={"ACME": 50.0})
    b.enter(1, "ACME", 10, 48.5, 53.0)
    assert b.exit("ACME", 4) is True
    assert b.protect("ACME", 6, 48.5, 53.0) is True
    legs = b.fake.open_orders("ACME")
    assert sorted(o.order_type for o in legs) == ["limit", "stop"] and all(o.qty == 6 for o in legs)
