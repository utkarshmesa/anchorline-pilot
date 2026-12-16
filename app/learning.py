"""Per-source trust. trust = (wins + 3) / (wins + losses + 5); score = materiality/5 * confidence * trust."""


def source_key(feed: str, event_type: str) -> str:
    return f"{feed}:{event_type}"


def trust(wins: int, losses: int) -> float:
    return (wins + 3) / (wins + losses + 5)


def score(materiality: int, confidence: float, trust: float) -> float:
    return materiality / 5 * confidence * trust


def record_outcome(conn, source_key: str, pnl: float) -> None:
    win, loss = (1, 0) if pnl > 0 else (0, 1)
    conn.execute("insert into sources (key, wins, losses) values (%s,%s,%s) on conflict (key) do update "
                 "set wins = sources.wins + excluded.wins, losses = sources.losses + excluded.losses",
                 [source_key, win, loss])


def trust_for(conn, source_key: str) -> float:
    row = conn.execute("select wins, losses from sources where key = %s", [source_key]).fetchone()
    return trust(*row) if row else trust(0, 0)


def pct_change(start: float | None, now: float | None) -> float | None:
    """Percent change from start to now, or None when either is missing."""
    if not start or now is None:
        return None
    return (float(now) / float(start) - 1) * 100
