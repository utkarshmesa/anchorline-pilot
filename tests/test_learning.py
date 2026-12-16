import pytest

from app import learning


def test_source_key():
    assert learning.source_key("edgar", "earnings") == "edgar:earnings"


def test_trust_prior():
    assert learning.trust(0, 0) == 0.6
    assert learning.trust(0, 3) == 0.375


def test_score():
    assert learning.score(4, 0.8, 0.6) == pytest.approx(0.384)
    assert learning.score(3, 0.9, 0.6) == pytest.approx(0.324)  # plan said < 0.30; arithmetic says 0.324
    assert learning.score(3, 0.8, 0.6) < 0.30  # a mid event at lower confidence from an unproven source does not trade


def test_record_outcome_upserts(conn):
    learning.record_outcome(conn, "alpaca:earnings", 12.5)
    learning.record_outcome(conn, "alpaca:earnings", -3.0)
    learning.record_outcome(conn, "alpaca:earnings", 0.0)
    assert conn.execute("select wins, losses from sources where key='alpaca:earnings'").fetchone() == (1, 2)
    assert learning.trust_for(conn, "alpaca:earnings") == pytest.approx(4 / 8)
    assert learning.trust_for(conn, "edgar:other") == 0.6


def test_benchmark_return():
    from app import learning
    assert round(learning.pct_change(690.0, 700.0), 4) == 1.4493
    assert learning.pct_change(0, 700.0) is None and learning.pct_change(690.0, None) is None
