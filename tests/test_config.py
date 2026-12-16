from app.config import DEFAULTS, validate_patch


def test_defaults_match_spec():
    assert DEFAULTS["position_cap_pct"] == 10
    assert DEFAULTS["entry_size_pct"] == 8
    assert DEFAULTS["hold_days"] == 2
    assert DEFAULTS["min_score"] == 0.30
    assert DEFAULTS["report_time_ist"] == "19:30"


def test_patch_clamps_and_drops_unknown():
    clean, notes = validate_patch({"position_cap_pct": 40, "leverage": 2}, DEFAULTS)
    assert clean == {"position_cap_pct": 25}
    text = " ".join(notes)
    assert "position_cap_pct" in text and "clamped" in text
    assert "leverage" in text and "ignored" in text


def test_entry_size_never_above_cap():
    clean, _ = validate_patch({"position_cap_pct": 5}, DEFAULTS)
    assert clean["entry_size_pct"] == 5


def test_sector_and_ticker_lists_validated():
    clean, notes = validate_patch(
        {"excluded_sectors": ["Energy", "Crypto"], "excluded_tickers": ["tsla", "BAD TICKER!"]}, DEFAULTS)
    assert clean["excluded_sectors"] == ["Energy"]
    assert clean["excluded_tickers"] == ["TSLA"]
    assert any("Crypto" in n for n in notes)


def test_time_format():
    clean, notes = validate_patch({"report_time_ist": "7pm"}, DEFAULTS)
    assert "report_time_ist" not in clean and notes
    clean, _ = validate_patch({"report_time_ist": "18:45"}, DEFAULTS)
    assert clean["report_time_ist"] == "18:45"
