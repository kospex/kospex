import sqlite3

import pytest

from kospex.db import journal as J


def _db(path, mode):
    conn = sqlite3.connect(path, timeout=0.2)
    conn.execute(f"PRAGMA journal_mode={mode}").fetchone()
    conn.execute("CREATE TABLE t (n)")
    conn.executemany("INSERT INTO t VALUES (?)", [(1,), (2,), (3,)])
    conn.commit()
    return conn


@pytest.mark.parametrize("start,end", [("delete", "wal"), ("wal", "delete")])
def test_switches_both_ways(tmp_path, start, end):
    conn = _db(tmp_path / "a.db", start)
    assert J.switch_journal_mode(conn, end) == end
    assert J.journal_mode(conn) == end


def test_to_wal_while_something_is_reading(tmp_path):
    conn = _db(tmp_path / "a.db", "delete")
    reader = sqlite3.connect(tmp_path / "a.db")
    cursor = reader.execute("SELECT n FROM t")
    cursor.fetchone()
    with pytest.raises(J.DatabaseInUse):
        J.switch_journal_mode(conn, "wal")
    reader.close()


def test_to_delete_while_another_connection_is_open_and_idle(tmp_path):
    conn = _db(tmp_path / "a.db", "wal")
    other = sqlite3.connect(tmp_path / "a.db")
    other.execute("SELECT n FROM t").fetchall()
    with pytest.raises(J.DatabaseInUse):
        J.switch_journal_mode(conn, "delete")
    assert J.journal_mode(conn) == "wal"
    other.close()
