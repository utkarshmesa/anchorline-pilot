from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import market

ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")
DAYS = [date(2026, 12, d) for d in (14, 15, 16, 17, 18)]
END = date(2026, 12, 18)


def et(d, h, m):
    return datetime(2026, 12, d, h, m, tzinfo=ET)


def test_window_open_1000_et():
    assert market.in_entry_window(et(15, 10, 0), DAYS, END) is True
    assert market.in_entry_window(et(15, 9, 40), DAYS, END) is False
    assert market.in_entry_window(et(15, 15, 5), DAYS, END) is False


def test_window_closed_on_non_trading_day():
    assert market.in_entry_window(datetime(2026, 12, 19, 10, 0, tzinfo=ET), DAYS, END) is False


def test_last_day_no_entries_after_noon():
    assert market.in_entry_window(et(18, 12, 1), DAYS, END) is False
    assert market.in_entry_window(et(18, 11, 59), DAYS, END) is True


def test_due_next_day():
    assert market.due_at(date(2026, 12, 14), DAYS, 2) == et(15, 15, 30)


def test_due_clipped_to_window_end():
    assert market.due_at(date(2026, 12, 17), DAYS, 3) == et(18, 15, 30)


def test_flatten_time():
    assert market.is_flatten_time(et(18, 15, 31), END) is True
    assert market.is_flatten_time(et(18, 15, 29), END) is False
    assert market.is_flatten_time(et(17, 15, 31), END) is False


def test_report_due():
    t = lambda h, m: datetime(2026, 12, 16, h, m, tzinfo=IST)
    assert market.report_due(t(19, 31), "19:30", True, False) is True
    assert market.report_due(t(19, 31), "19:30", True, True) is False
    assert market.report_due(t(19, 29), "19:30", True, False) is False
