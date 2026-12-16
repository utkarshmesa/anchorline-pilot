"""Postgres helpers: connect, migrate, tick lock, active settings. Plain SQL, psycopg 3."""
import os
import sys
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from app.config import DEFAULTS

SCHEMA = Path(__file__).with_name("schema.sql")


def connect() -> psycopg.Connection:
    # prepare_threshold=None: safe behind a transaction pooler (Neon/Supabase pooled URLs)
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, prepare_threshold=None)


def migrate(conn) -> None:
    conn.execute(SCHEMA.read_text())
    conn.execute("insert into tick_lock (id, locked_until) values (1, 'epoch') on conflict do nothing")
    if conn.execute("select count(*) from config_versions").fetchone()[0] == 0:
        conn.execute("insert into config_versions (settings, note) values (%s, 'defaults')", [Jsonb(DEFAULTS)])
    for i in range(1, 15):
        conn.execute("insert into families (id, name, share_pct) values (%s, %s, %s) on conflict do nothing",
                     [i, f"Family {i}", 100 / 14])


def claim_lock(conn) -> bool:
    row = conn.execute("update tick_lock set locked_until = now() + interval '60 seconds' "
                       "where id = 1 and locked_until < now() returning id").fetchone()
    return row is not None


def release_lock(conn) -> None:
    conn.execute("update tick_lock set locked_until = now() where id = 1")


def active_settings(conn) -> tuple[int, dict, str]:
    vid, settings, note = conn.execute(
        "select id, settings, standing_note from config_versions order by id desc limit 1").fetchone()
    return vid, {**DEFAULTS, **settings}, note or ""


if __name__ == "__main__" and sys.argv[1:] == ["migrate"]:
    with connect() as c:
        migrate(c)
    print("migrated")
