import os
import sqlite3
from datetime import datetime

import pytest

from kospex.db import backup as B

WHEN = datetime(2026, 11, 29, 9, 5, 7)


def _make_db(path, mode="delete", rows=500):
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA journal_mode={mode}").fetchone()
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE t (n)")
    conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    conn.commit()
    return conn


def _count(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]
    finally:
        conn.close()


def test_target_names(tmp_path):
    db = tmp_path / "kospex.db"
    assert B.target_for(db, now=WHEN) == tmp_path / "backups" / "kospex-20261129-090507.db"
    assert B.target_for(db, label="pre-0016", now=WHEN).name == "kospex-20261129-090507-pre-0016.db"
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    assert B.target_for(db, out=folder, now=WHEN).parent == folder
    assert B.target_for(db, out=tmp_path / "x.db", now=WHEN) == tmp_path / "x.db"


@pytest.mark.parametrize("label", ["", "a b", "a/b", "x" * 41, "é"])
def test_bad_label(tmp_path, label):
    with pytest.raises(B.BackupError):
        B.target_for(tmp_path / "kospex.db", label=label, now=WHEN)


def test_backup_includes_rows_still_in_the_wal(tmp_path):
    db = tmp_path / "kospex.db"
    writer = _make_db(db, mode="wal")
    assert os.path.getsize(f"{db}-wal") > 0
    target = B.take_backup(db, tmp_path / "backups" / "copy.db")
    assert _count(target) == 500
    assert sorted(p.name for p in target.parent.iterdir()) == ["copy.db"]
    conn = sqlite3.connect(target)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    conn.close()
    writer.close()


def test_backup_copies_the_file_mode(tmp_path):
    db = tmp_path / "kospex.db"
    _make_db(db).close()
    os.chmod(db, 0o640)
    target = B.take_backup(db, tmp_path / "copy.db")
    assert os.stat(target).st_mode & 0o777 == 0o640


def test_never_overwrites(tmp_path):
    db = tmp_path / "kospex.db"
    _make_db(db).close()
    target = tmp_path / "copy.db"
    target.write_text("keep me")
    with pytest.raises(B.BackupError, match="exists"):
        B.take_backup(db, target)
    assert target.read_text() == "keep me"


def test_not_enough_space(tmp_path, monkeypatch):
    db = tmp_path / "kospex.db"
    _make_db(db).close()
    monkeypatch.setattr(B.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    with pytest.raises(B.BackupError, match="space"):
        B.take_backup(db, tmp_path / "backups" / "copy.db")
    assert not list((tmp_path / "backups").glob("*"))


def test_missing_database(tmp_path):
    with pytest.raises(B.BackupError):
        B.take_backup(tmp_path / "kospex.db", tmp_path / "copy.db")
    assert not list(tmp_path.iterdir())


def test_gives_up_on_a_locked_database(tmp_path):
    db = tmp_path / "kospex.db"
    holder = _make_db(db)
    holder.execute("BEGIN EXCLUSIVE")
    with pytest.raises(B.BackupError, match="stayed locked"):
        B.take_backup(db, tmp_path / "copy.db", busy_limit=0.5)
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("copy")) == []
    holder.rollback()
    holder.close()


@pytest.mark.parametrize("failure", [KeyboardInterrupt, RuntimeError])
def test_a_failure_leaves_nothing(tmp_path, monkeypatch, failure):
    db = tmp_path / "kospex.db"
    _make_db(db).close()

    def boom(conn):
        raise failure()

    monkeypatch.setattr(B, "_verify", boom)
    with pytest.raises(failure):
        B.take_backup(db, tmp_path / "out" / "copy.db")
    assert not list((tmp_path / "out").glob("*"))
