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


def _touch(folder, *names):
    folder.mkdir(exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"x")


def test_list_counts_only_this_databases_backups(tmp_path):
    _touch(tmp_path / "backups",
           "kospex-20261101-000000.db", "kospex-20261103-000000-pre-0016.db",
           "kospex-copy-20261102-000000.db", "kospex-20261104-000000.db.partial", "notes.txt")
    found = B.list_backups(tmp_path / "kospex.db")
    assert [(b.taken.day, b.label) for b in found] == [(3, "pre-0016"), (1, None)]


def test_prune_keeps_newest_unlabelled_and_all_labelled(tmp_path):
    _touch(tmp_path / "backups", *[f"kospex-2026110{d}-000000.db" for d in (1, 2, 3)],
           "kospex-20261001-000000-keep.db")
    doomed = B.prune_candidates(tmp_path / "kospex.db", keep=2)
    assert [b.path.name for b in doomed] == ["kospex-20261101-000000.db"]
    assert doomed[0].path.exists()
    with pytest.raises(B.BackupError):
        B.prune_candidates(tmp_path / "kospex.db", keep=0)


def test_unmanaged_files(tmp_path):
    db = tmp_path / "kospex.db"
    _touch(tmp_path, "kospex.db", "kospex.db-wal", "kospex.db-shm", "kospex.db-journal",
           "kospex.db.bak", "kospex.db-old", "kospex-git.duckdb")
    _touch(tmp_path / "backups", "kospex-20261101-000000.db")
    assert sorted(p.name for p in B.unmanaged_files(db)) == ["kospex.db-old", "kospex.db.bak"]


def test_a_database_not_named_db(tmp_path):
    db = tmp_path / "mydata.sqlite"
    _make_db(db).close()
    target = B.take_backup(db, B.target_for(db, now=WHEN))
    assert target.name == "mydata.sqlite-20261129-090507.db"
    assert [b.path for b in B.list_backups(db)] == [target]


def test_relative_out_with_spaces(tmp_path, monkeypatch):
    db = tmp_path / "kospex.db"
    _make_db(db).close()
    (tmp_path / "my copies").mkdir()
    monkeypatch.chdir(tmp_path)
    target = B.take_backup(db, B.target_for(db, out=B.Path("my copies/a b.db")))
    assert _count(tmp_path / "my copies" / "a b.db") == 500 and target.exists()
