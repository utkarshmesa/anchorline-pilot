from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app import charts

ET = ZoneInfo("America/New_York")
DAYS = [date(2026, 12, d) for d in (14, 15, 16, 17, 18)]


def et(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=ET)


def test_nice_ticks_are_round_and_cover_the_range():
    assert charts.nice_ticks(99_820, 100_430) == [99_800, 100_000, 100_200, 100_400, 100_600]
    t = charts.nice_ticks(100_000, 100_000)
    assert t[0] < 100_000 < t[-1] and len(t) >= 3


def test_week_x_maps_trading_time():
    w = charts.Week(DAYS, x0=0, width=500)
    assert w.x(et(14, 9, 30)) == 0
    assert w.x(et(14, 16, 0)) == 100
    assert w.x(et(15, 12, 45)) == 150          # halfway through day 2
    assert w.x(et(14, 20, 0)) == 100           # after the close clamps to the close
    assert w.x(et(19, 10, 0)) == 500           # after the pilot clamps to its end


def test_week_chart_draws_a_bar_per_trade_and_now():
    rows = [{"ticker": "ACME", "start": et(15, 10), "end": et(17, 15, 30), "closed": False, "pnl": None}]
    svg = charts.week_chart(DAYS, rows, now=et(16, 12))
    assert "ACME" in svg and 'class="now"' in svg and 'class="bar open"' in svg
    assert "Mon 14" in svg and "Fri 18" in svg


def test_week_chart_empty_still_draws_axis():
    svg = charts.week_chart(DAYS, [], now=et(16, 12))
    assert "Mon 14" in svg and 'class="bar' not in svg


def test_equity_chart_has_reference_and_ticks():
    pts = [(et(16, 10), 100_000.0), (et(16, 11), 100_120.0), (et(16, 12), 99_950.0)]
    svg = charts.equity_chart(pts, start=100_000)
    assert 'class="ref"' in svg and "$100,000" in svg and "<polyline" in svg


def test_equity_chart_with_one_point_draws_no_line():
    svg = charts.equity_chart([(et(16, 10), 100_000.0)], start=100_000)
    assert "<polyline" not in svg and 'class="ref"' in svg


def test_finding_no_buys_names_the_top_reason():
    s = charts.finding(open_rows=[], ideas=14, reasons=[("direction neutral, long only", 10), ("ticker not verified", 4)])
    assert s.startswith("No buys yet") and "14 ideas" in s and "neutral" in s


def test_finding_with_positions_names_next_sale():
    rows = [{"ticker": "ACME", "due": et(17, 15, 30), "value": 8_064.0},
            {"ticker": "BETA", "due": et(18, 12), "value": 7_900.0}]
    s = charts.finding(open_rows=rows, ideas=20, reasons=[])
    assert s == "2 open positions worth $15,964; ACME sells by Thu 15:30 ET."


def test_equity_x_labels_name_each_day_once():
    import re
    pts = [(et(14, 9, 30), 100_000.0), (et(16, 11, 30), 100_200.0)]
    labels = re.findall(r">(\w{3} \d\d)<", charts.equity_chart(pts, start=100_000))
    assert labels == ["Mon 14", "Tue 15", "Wed 16"]


def test_compact_charts_for_phones():
    pts = [(et(14, 9, 30), 100_000.0), (et(16, 11, 30), 100_200.0)]
    assert 'viewBox="0 0 360' in charts.equity_chart(pts, start=100_000, width=360, height=200)
    svg = charts.week_chart(DAYS, [], now=et(16, 12), width=360, compact=True)
    assert ">Mon<" in svg and "Mon 14" not in svg


def test_edge_labels_are_pulled_inside_the_plot():
    pts = [(et(14, 9, 30), 100_000.0), (et(16, 11, 30), 100_200.0)]
    svg = charts.equity_chart(pts, start=100_000)
    assert 'text-anchor="end">Wed 16<' in svg            # the last label ends at the plot's right edge
    early = charts.equity_chart([(et(14, 11, 50), 1.0), (et(16, 11, 30), 2.0)], start=1.0)
    assert 'text-anchor="start">Mon 14<' in early        # a label at the left edge starts there


def test_now_line_is_drawn_under_the_labels():
    rows = [{"ticker": "PLUG", "start": et(15, 10), "end": et(16, 10), "closed": True, "pnl": -231.48}]
    svg = charts.week_chart(DAYS, rows, now=et(16, 11))
    assert svg.index('class="now"') < svg.index('class="end"')


def test_each_ticker_keeps_one_line_colour():
    assert charts.ticker_colour("CRWD") == charts.ticker_colour("CRWD")
    assert charts.ticker_colour("CRWD") in charts.LINE_COLOURS
    assert charts.ticker_colour("crwd") == charts.ticker_colour("CRWD")


def test_week_chart_draws_each_trade_as_a_coloured_line_with_stops():
    rows = [{"ticker": "PLUG", "start": et(15, 10), "end": et(16, 10), "closed": True, "pnl": -231.48}]
    svg = charts.week_chart(DAYS, rows, now=et(16, 11))
    colour = charts.ticker_colour("PLUG")
    assert f'class="bullet" fill="{colour}"' in svg and f'stroke="{colour}"' in svg
    assert svg.count('class="stop"') == 2          # a buy stop and a sell stop


def test_line_weight_follows_position_size():
    rows = [{"ticker": "BIG", "start": et(15, 10), "end": et(16, 10), "closed": True, "pnl": 1.0, "value": 8000},
            {"ticker": "SML", "start": et(15, 10), "end": et(16, 10), "closed": True, "pnl": 1.0, "value": 2000}]
    import re
    widths = [float(w) for w in re.findall(r'class="bar closed"[^>]*stroke-width="([\d.]+)"', charts.week_chart(DAYS, rows, now=et(16, 11)))]
    assert widths[0] > widths[1]
