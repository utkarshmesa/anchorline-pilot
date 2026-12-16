from app import db
from app.config import DEFAULTS


def test_lock_claim_once(conn):
    assert db.claim_lock(conn) is True
    assert db.claim_lock(conn) is False
    db.release_lock(conn)
    assert db.claim_lock(conn) is True


def test_migrate_seeds_config_and_families(conn):
    version, settings, note = db.active_settings(conn)
    assert version == 1 and settings == DEFAULTS and note == ""
    n, share = conn.execute("select count(*), min(share_pct) from families").fetchone()
    assert n == 14 and round(float(share), 2) == 7.14


def test_migrate_is_idempotent(conn):
    db.migrate(conn)
    assert conn.execute("select count(*) from config_versions").fetchone()[0] == 1
    assert conn.execute("select count(*) from families").fetchone()[0] == 14
