"""Settings defaults, bounds and patch validation. Pure: no I/O."""
import re

AUTHORISED_SENDER = "squad_1@pg27.mesaschool.co"

SECTORS = [
    "Technology", "Healthcare", "Financials", "Energy", "Industrials",
    "Consumer Discretionary", "Consumer Staples", "Utilities", "Real Estate",
    "Materials", "Communication Services",
]

DEFAULTS = {
    "position_cap_pct": 10,
    "entry_size_pct": 8,
    "cash_reserve_pct": 5,
    "hold_days": 2,
    "stop_loss_pct": 3,
    "take_profit_pct": 6,
    "min_score": 0.30,
    "max_new_trades_per_day": 6,
    "daily_loss_halt_pct": 3,
    "excluded_tickers": [],
    "excluded_sectors": [],
    "entries_paused": False,
    "close_all_now": False,
    "report_time_ist": "19:30",
}

# Numeric bounds an email may set. entry_size_pct's upper bound is the cap (checked below).
BOUNDS = {
    "position_cap_pct": (1, 25),
    "entry_size_pct": (0.5, 25),
    "cash_reserve_pct": (0, 50),
    "hold_days": (1, 5),
    "stop_loss_pct": (0.5, 20),
    "take_profit_pct": (0.5, 50),
    "min_score": (0, 1),
    "max_new_trades_per_day": (0, 20),
    "daily_loss_halt_pct": (0.5, 20),
}
INT_KEYS = {"hold_days", "max_new_trades_per_day"}
BOOL_KEYS = {"entries_paused", "close_all_now"}

# Fixed constants (not settable by email).
ENTRY_START_ET = (9, 45)
ENTRY_END_ET = (15, 0)
LAST_DAY_ENTRY_END_ET = (12, 0)
EXIT_TIME_ET = (15, 30)
MIN_PRICE = 5.0
MIN_PREV_DOLLAR_VOLUME = 10_000_000
MAX_UP_FROM_PREV_CLOSE_PCT = 6.0
NEWS_MAX_AGE_H = 18
MAX_LLM_CALLS_PER_TICK = 6
DEFAULT_PILOT_START = "2026-12-14"
DEFAULT_PILOT_END = "2026-12-18"

_TICKER = re.compile(r"^[A-Z][A-Z.]{0,5}$")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def validate_patch(patch: dict, current: dict) -> tuple[dict, list[str]]:
    """Return (clean patch, notes on what was clamped or ignored)."""
    clean, notes = {}, []
    for key, value in (patch or {}).items():
        if key not in DEFAULTS:
            notes.append(f"{key}: ignored (not a known setting)")
        elif key in BOUNDS:
            try:
                num = float(value)
                if isinstance(value, bool):
                    raise ValueError
            except (TypeError, ValueError):
                notes.append(f"{key}: ignored (not a number: {value!r})")
                continue
            lo, hi = BOUNDS[key]
            fixed = min(max(num, lo), hi)
            if fixed != num:
                notes.append(f"{key}: clamped from {value} to {fixed:g} (allowed {lo}-{hi})")
            clean[key] = int(round(fixed)) if key in INT_KEYS else (int(fixed) if fixed == int(fixed) else fixed)
        elif key in BOOL_KEYS:
            if isinstance(value, bool):
                clean[key] = value
            else:
                notes.append(f"{key}: ignored (must be true or false)")
        elif key == "excluded_tickers":
            if not isinstance(value, list):
                notes.append(f"{key}: ignored (must be a list)")
                continue
            good = []
            for t in value:
                t2 = str(t).strip().upper()
                if _TICKER.match(t2):
                    good.append(t2)
                else:
                    notes.append(f"{key}: ignored {t!r} (not a ticker)")
            clean[key] = good
        elif key == "excluded_sectors":
            if not isinstance(value, list):
                notes.append(f"{key}: ignored (must be a list)")
                continue
            by_lower = {s.lower(): s for s in SECTORS}
            good = []
            for s in value:
                hit = by_lower.get(str(s).strip().lower())
                if hit:
                    good.append(hit)
                else:
                    notes.append(f"{key}: ignored {s!r} (not one of the fixed sectors)")
            clean[key] = good
        elif key == "report_time_ist":
            if isinstance(value, str) and _HHMM.match(value.strip()):
                clean[key] = value.strip()
            else:
                notes.append(f"{key}: ignored {value!r} (must be HH:MM, 24-hour)")
    # entry size may never exceed the cap
    cap = clean.get("position_cap_pct", current.get("position_cap_pct", DEFAULTS["position_cap_pct"]))
    size = clean.get("entry_size_pct", current.get("entry_size_pct", DEFAULTS["entry_size_pct"]))
    if size > cap:
        clean["entry_size_pct"] = cap
        notes.append(f"entry_size_pct: set to {cap:g} so it does not exceed position_cap_pct")
    return clean, notes
