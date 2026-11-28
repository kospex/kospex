"""In WAL mode, a transaction that reads before writing must take the write lock first."""
import sqlite3

import pytest
import sqlite_utils

import kospex_schema as KospexSchema
import kospex.org_sync_manifest as M
from kospex.db.migrator import Migrator
from kospex_query import KospexQuery

ORG = "github.com~acme"
REPO = "github.com~acme~widget"


@pytest.fixture
def wal_db(tmp_path):
    path = tmp_path / "kospex.db"
    db = sqlite_utils.Database(path)
    for create_sql in KospexSchema.DB_CREATE_STATEMENTS.values():
        db.execute(create_sql)
    Migrator(db).apply_pending()
    db.conn.commit()
    assert db.conn.execute("PRAGMA journal_mode=wal").fetchone()[0] == "wal"
    return db, path


def _with_rival_writer(db, path, action):
    """Run action(); as its first write starts, another connection tries to commit."""
    seen = []

    def on_statement(sql):
        if seen or not sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            return
        rival = sqlite3.connect(path, timeout=0.1)
        try:
            rival.execute("CREATE TABLE IF NOT EXISTS rival (n)")
            rival.commit()
            seen.append("committed")
        except sqlite3.OperationalError as exc:
            seen.append(str(exc))
        finally:
            rival.close()

    db.conn.set_trace_callback(on_statement)
    try:
        result = action()
    finally:
        db.conn.set_trace_callback(None)
    assert seen == ["database is locked"], "the rival should have had to wait"
    return result


def _item(repo_id):
    return {"_repo_id": repo_id, "provider_repo_id": "github.com:1", "archived": False,
            "fork": False, "private": False, "pushed_at": "2026-11-01T00:00:00Z"}


def test_refresh_developer_stats(wal_db):
    db, path = wal_db
    db.table("commits").insert({
        "_repo_id": REPO, "hash": "a" * 40, "author_email": "a@example.com",
        "committer_email": "a@example.com", "author_when": "2026-01-01T00:00:00+00:00",
        "committer_when": "2026-01-01T00:00:00+00:00", "parents": 1,
        "_git_server": "github.com", "_git_owner": "acme", "_git_repo": "widget",
    }, pk=["_repo_id", "hash"])
    query = KospexQuery(kospex_db=db)
    assert _with_rival_writer(db, path, lambda: query.refresh_developer_stats(REPO)) == 1


def test_save_listing(wal_db):
    db, path = wal_db
    assert _with_rival_writer(db, path, lambda: M.save_listing(db, ORG, [_item(REPO)]))


def test_refresh_listing(wal_db):
    db, path = wal_db
    run_id = M.save_listing(db, ORG, [_item(REPO)])
    _with_rival_writer(db, path, lambda: M.refresh_listing(db, run_id, [_item(REPO)]))


def test_close_run_if_done(wal_db):
    db, path = wal_db
    run_id = M.save_listing(db, ORG, [_item(REPO)])
    db.execute(f"UPDATE {M.TBL_ORG_SYNC_ITEMS} SET status = 'synced'")
    assert _with_rival_writer(db, path, lambda: M.close_run_if_done(db, run_id)) is True


def test_write_transaction_rolls_back_and_nests(wal_db):
    from kospex.db.transaction import write_transaction
    db, _ = wal_db
    db.execute("CREATE TABLE t (n)")
    with pytest.raises(RuntimeError):
        with write_transaction(db):
            db.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("boom")
    with db.atomic():
        with write_transaction(db):
            db.execute("INSERT INTO t VALUES (2)")
    assert db.conn.execute("SELECT n FROM t").fetchall() == [(2,)]
    assert not db.conn.in_transaction
