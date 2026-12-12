"""Database access (psycopg 3, connection pool, dict rows)."""
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import get_settings

_pool: ConnectionPool | None = None


def _mark_used(c: psycopg.Connection) -> None:
    c._cf_used = time.monotonic()


def _check_if_idle(c: psycopg.Connection) -> None:
    """A liveness ping costs a full round trip to the database, so only ping connections that sat idle for a while."""
    if time.monotonic() - getattr(c, "_cf_used", 0) > 20:
        ConnectionPool.check_connection(c)


# ---------------------------------------------------------------- short cache for reference data
# Treatments, prices, approved texts and clinic settings change rarely but are read many times per message, and every
# query is a round trip to the database. NEVER use this for appointments, slots, patients or chat data.
REF_TTL_SECONDS = 60
_ref: dict = {}


def cached_all(c: psycopg.Connection, sql: str, params: Any = None) -> list[dict]:
    key = (sql, repr(params))
    hit = _ref.get(key)
    if hit and time.monotonic() - hit[0] < REF_TTL_SECONDS:
        return [dict(r) for r in hit[1]]
    rows = fetch_all(c, sql, params)
    if len(_ref) > 2000:
        _ref.clear()
    _ref[key] = (time.monotonic(), rows)
    return [dict(r) for r in rows]


def clear_ref_cache() -> None:
    _ref.clear()


def init_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        s = get_settings()
        # prepare_threshold=None: safe behind Supabase's transaction pooler (pgbouncer)
        _pool = ConnectionPool(
            s.database_url,
            min_size=s.db_pool_min,
            max_size=s.db_pool_max,
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            open=False,
            check=_check_if_idle,        # replace connections Supabase closed while idle
            reset=_mark_used,
            max_idle=240,
        )
        _pool.open(wait=True, timeout=15)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def conn() -> Iterator[psycopg.Connection]:
    """One transaction per `with` block: commits on success, rolls back on error."""
    pool = init_pool()
    with pool.connection() as c:
        yield c


def fetch_all(c: psycopg.Connection, sql: str, params: Any = None) -> list[dict]:
    return list(c.execute(sql, params).fetchall())


def fetch_one(c: psycopg.Connection, sql: str, params: Any = None) -> dict | None:
    return c.execute(sql, params).fetchone()


def now_local() -> datetime:
    return datetime.now(get_settings().tz)


def today_local():
    return now_local().date()
