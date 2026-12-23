"""db.connect() is one transaction; db.read() sends no BEGIN/COMMIT."""
import pytest
from psycopg.pq import TransactionStatus

import db


@pytest.fixture
def scratch_table():
    with db.connect() as conn:
        conn.execute("CREATE TABLE scratch (x INTEGER)")


def count() -> int:
    with db.read() as conn:
        return conn.execute("SELECT count(*) AS n FROM scratch").fetchone()["n"]


def test_read_opens_no_transaction(scratch_table):
    with db.read() as conn:
        conn.execute("SELECT 1").fetchone()
        assert conn.info.transaction_status == TransactionStatus.IDLE


def test_connect_commits_on_success(scratch_table):
    with db.connect() as conn:
        conn.execute("INSERT INTO scratch VALUES (1)")
        conn.execute("INSERT INTO scratch VALUES (2)")
    assert count() == 2


def test_connect_rolls_back_everything_on_error(scratch_table):
    with pytest.raises(RuntimeError):
        with db.connect() as conn:
            conn.execute("INSERT INTO scratch VALUES (1)")
            raise RuntimeError("fails after the first write")
    assert count() == 0
