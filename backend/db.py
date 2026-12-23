"""PostgreSQL connection handling, shared by auth.py and profile_store.py.

Connection settings come from the DB_* variables in .env (see .env.example).
Every table this application owns lives in SCHEMA; tests point that at a
throwaway schema so a test run never touches real data.

Use connect() for writes and for reads that must agree with each other (one
transaction); use read() for a single SELECT (one round trip, no BEGIN/COMMIT).
"""

import os
import threading
from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# Schema holding this application's tables. Tests point this at a throwaway schema.
SCHEMA = "public"

_REQUIRED_SETTINGS = ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()

def settings() -> dict:
    """Read the connection settings from the environment. DB_PORT is optional (default 5432)."""
    missing = [name for name in _REQUIRED_SETTINGS if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"Missing database settings in .env: {', '.join(missing)}")
    return {
        "host": os.environ["DB_HOST"],
        "port": os.environ.get("DB_PORT") or "5432",
        "dbname": os.environ["DB_NAME"],
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
    }

def open_pool() -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(
                # autocommit: connect() opens its own transaction, read() needs none.
                # No connection ever changes mode, so none can return to the pool in the wrong one.
                kwargs={**settings(), "options": f"-c search_path={SCHEMA}", "row_factory": dict_row,
                        "autocommit": True},
                min_size=1,
                max_size=int(os.environ.get("DB_POOL_SIZE", 5)),
                max_idle=300,
                max_lifetime=1800,
                open=True,
                name="ucp-client"
            )
        return _pool

def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None

@contextmanager
def connect() -> Iterator[psycopg.Connection]:
    """A transaction: everything inside commits together, or rolls back on error."""
    with open_pool().connection() as conn, conn.transaction():
        yield conn


@contextmanager
def read() -> Iterator[psycopg.Connection]:
    """For a single read-only statement: no transaction, one round trip.

    Each statement runs and commits on its own, so never write inside this block.
    Use connect() for anything that writes or needs several statements to agree.
    """
    with open_pool().connection() as conn:
        yield conn
