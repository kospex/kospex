"""Read and switch a database's journal mode.

The mode is stored in the database file, so it only has to be set once.
"""
import sqlite3


class DatabaseInUse(Exception):
    """SQLite would not change the mode because another connection has the database."""


def journal_mode(conn: sqlite3.Connection) -> str:
    return conn.execute("PRAGMA journal_mode").fetchone()[0].lower()


def switch_journal_mode(conn: sqlite3.Connection, mode: str) -> str:
    """Switch to `mode` ("wal" or "delete") and return the mode read back."""
    if mode not in ("wal", "delete"):
        raise ValueError(f"Unsupported journal mode: {mode}")
    conn.commit()  # the mode cannot change inside a transaction
    try:
        conn.execute(f"PRAGMA journal_mode={mode}").fetchone()
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            raise DatabaseInUse(str(exc)) from exc
        raise
    # A refusal can also be silent: SQLite just reports the old mode
    if (now := journal_mode(conn)) != mode:
        raise DatabaseInUse(f"The database is still in {now} mode")
    return now
