"""Pure market-time logic. No I/O. Trading days come from Alpaca's calendar (passed in)."""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from app.config import ENTRY_END_ET, ENTRY_START_ET, EXIT_TIME_ET, LAST_DAY_ENTRY_END_ET

ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")


def in_entry_window(now_et: datetime, trading_days: list[date], pilot_end: date) -> bool:
    now_et = now_et.astimezone(ET)
    day = now_et.date()
    if day not in trading_days or day > pilot_end:
        return False
    end = LAST_DAY_ENTRY_END_ET if day == pilot_end else ENTRY_END_ET
    return time(*ENTRY_START_ET) <= now_et.time() < time(*end)


def due_at(entry_day: date, trading_days: list[date], hold_days: int) -> datetime:
    """15:30 ET on trading day number hold_days (entry day = 1), clipped to the last trading day."""
    later = sorted(d for d in trading_days if d >= entry_day)
    if not later:
        later = [entry_day]
    day = later[min(hold_days, len(later)) - 1]
    return datetime.combine(day, time(*EXIT_TIME_ET), tzinfo=ET)


def is_flatten_time(now_et: datetime, pilot_end: date) -> bool:
    now_et = now_et.astimezone(ET)
    return now_et.date() == pilot_end and now_et.time() >= time(*EXIT_TIME_ET)


def report_due(now_ist: datetime, report_time_ist: str, is_weekday_trading_day: bool, already_sent: bool) -> bool:
    if already_sent or not is_weekday_trading_day:
        return False
    h, m = map(int, report_time_ist.split(":"))
    return now_ist.astimezone(IST).time() >= time(h, m)
