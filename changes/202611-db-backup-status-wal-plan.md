# `kospex db`: status, backup and WAL Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** New databases use WAL, existing ones switch on request, and `kospex db` shows status and takes verified backups.

**Architecture:** Two small library modules (`kospex/db/backup.py`, `kospex/db/journal.py`) that take paths or connections and print nothing, a thin `db` Click group, and one helper that makes read-then-write transactions safe under WAL. The helper lands first, so WAL never becomes the default with that failure in place.

**Tech Stack:** Python 3.12, stdlib `sqlite3`, sqlite-utils, Click, pytest.

**Spec:** `changes/202611-db-backup-status-wal.md`

## Global Constraints

- SQL must run on SQLite 3.26 (`tests/conftest.py` enforces functions). No `VACUUM INTO`.
- No database migration, no `busy_timeout` setting, no connection helper.
- Existing databases never change journal mode except by `journal-mode ... -apply`.
- No setting turns WAL off for new databases.
- Library modules under `kospex/db/` do not print. Import them inside functions from `kospex_schema.py`, `kospex_query.py` and `kospex/org_sync_manifest.py` (`kospex.db` imports `kospex_schema`).
- Options are single-dash, like the rest of kospex: `-out`, `-label`, `-list`, `-prune`, `-keep`, `-apply`.
- Print paths with `click.echo`, never as Rich markup.
- Tests never touch `~/kospex`.
- Work in a worktree and run `PYTHONPATH=$PWD/src pytest`. If the guard refuses that, set `sys.path` in-process as CLAUDE.md describes.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. No session URLs.

## Review Focus

- A relative `-out` path, or a path with spaces, produces a backup at that place (Task 3).
- `KOSPEX_DB` named without `.db` (say `mydata.sqlite`): backups are named, listed and pruned under that name (Task 3).
- `backups` exists as a file: one-line error, exit 1, no traceback (Task 5).
- `-keep 0` or a negative number is refused and nothing is deleted (Task 5).
- `db status` never counts the `backups/` folder or `-wal`/`-shm`/`-journal` as unmanaged files (Task 3).

---

### Task 1: Write transactions take the lock first

In WAL mode, a transaction that reads and then writes gets `database is locked` at once if another connection committed in between. Reproduced through `refresh_developer_stats()`, which every sync runs.

**Files:**
- Create: `src/kospex/db/transaction.py`
- Modify: `src/kospex_query.py` (`refresh_developer_stats`), `src/kospex/org_sync_manifest.py` (`save_listing`, `close_run_if_done`, `refresh_listing`)
- Test: `tests/test_wal_write_transactions.py`

**Interfaces:**
- Produces: `write_transaction(db: sqlite_utils.Database)`, a context manager.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run them and watch them fail**

Run: `PYTHONPATH=$PWD/src pytest tests/test_wal_write_transactions.py -v`
Expected: the four call-site tests fail with `OperationalError: database is locked`; the last fails on the missing module. If a call-site test fails for another reason (item fields, status name), fix the test data before going on.

- [ ] **Step 3: Implement `write_transaction(db)` in `src/kospex/db/transaction.py`**

```python
@contextmanager
def write_transaction(db):
    """db.atomic(), but holding the write lock from the start.

    A transaction that reads first and writes later fails in WAL mode, with no
    wait, if another connection committed in between.
    """
    if db.conn.in_transaction:
        with db.atomic():  # already inside one: a savepoint
            yield db
        return
    db.conn.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.conn.execute("COMMIT")
    except BaseException:
        db.conn.rollback()
        raise
```

- [ ] **Step 4: Use it** in place of `atomic()` in the four functions named above, and nowhere else. The other `atomic()` blocks write first. Add a CHANGELOG-free code comment only where the docstring above is not enough.

- [ ] **Step 5: Run**

Run: `PYTHONPATH=$PWD/src pytest tests/test_wal_write_transactions.py tests/test_org_sync_manifest.py tests/test_developer_stats_sync.py -q`
Expected: all pass.

- [ ] **Step 6: Commit** — `fix: take the write lock first in read-then-write transactions (#119)`

---

### Task 2: Take a backup

**Files:**
- Create: `src/kospex/db/backup.py`
- Test: `tests/test_db_backup.py`

**Interfaces:**
- Produces:
  - `class BackupError(Exception)`: message is the one line shown to the user.
  - `backup_dir(db_path: Path) -> Path` — `db_path.parent / "backups"`
  - `stem_for(db_path: Path) -> str` — file name, minus a trailing `.db` only
  - `target_for(db_path: Path, out: Path | None = None, label: str | None = None, now: datetime | None = None) -> Path`
  - `required_bytes(db_path: Path) -> int` — `(db + -wal) * 1.1`
  - `take_backup(db_path: Path, target: Path, busy_limit: float = 60.0) -> Path`

- [ ] **Step 1: Write the failing tests**

```python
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
    with pytest.raises(B.BackupError, match="locked"):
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
```

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_db_backup.py -q`. Expected: collection fails, no module `kospex.db.backup`.

- [ ] **Step 3: Implement `backup.py`**

Order inside `take_backup`: check the source exists (never let `sqlite3.connect` create it), target does not exist, make the parent folder, check space, create `target + ".partial"` with `os.open(..., O_CREAT | O_EXCL, 0o600)`, copy, set the copy to `delete` mode, `_verify(conn)` (`PRAGMA quick_check` must return `[("ok",)]`), close, `chmod` to the source's mode, check the target again, `os.rename`. Any `BaseException` removes the partial file and its `-wal`, `-shm`, `-journal`. Turn `OSError` and `sqlite3.Error` into `BackupError`.

The copy is `src.backup(dst, progress=...)` with the source opened with `timeout=1`. `backup()` retries a locked database forever, so the progress callback gives up:

```python
blocked_since = None

def progress(status, remaining, total):
    nonlocal blocked_since
    if status not in (5, 6):  # SQLITE_BUSY, SQLITE_LOCKED
        blocked_since = None
        return
    blocked_since = blocked_since or time.monotonic()
    if time.monotonic() - blocked_since > busy_limit:
        raise BackupError("The database stayed locked, so no backup was made.")
```

- [ ] **Step 4:** Run the same command. Expected: all pass.

- [ ] **Step 5: Commit** — `feat: verified single-file database backup (#119)`

---

### Task 3: List, prune and unmanaged files

**Files:**
- Modify: `src/kospex/db/backup.py`
- Test: `tests/test_db_backup.py`

**Interfaces:**
- Consumes: `backup_dir`, `stem_for`, `take_backup`.
- Produces:
  - `@dataclass(frozen=True) class Backup: path: Path; taken: datetime; label: str | None; size: int`
  - `list_backups(db_path: Path) -> list[Backup]` — newest first
  - `prune_candidates(db_path: Path, keep: int) -> list[Backup]` — raises `BackupError` if `keep < 1`; deletes nothing
  - `unmanaged_files(db_path: Path) -> list[Path]`

A managed backup is a file in `backup_dir` matching `^{re.escape(stem)}-(\d{8}-\d{6})(?:-([A-Za-z0-9._-]{1,40}))?\.db$`.

- [ ] **Step 1: Write the failing tests** (append)

```python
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
```

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_db_backup.py -q`. Expected: the new tests fail with `AttributeError`.
- [ ] **Step 3:** Implement the three functions. `unmanaged_files` matches files only, in `db_path.parent`, whose name starts with `name + "."` or `name + "-"`, excluding `name + "-wal" / "-shm" / "-journal"`.
- [ ] **Step 4:** Run again. Expected: all pass.
- [ ] **Step 5: Commit** — `feat: list and prune managed database backups (#119)`

---

### Task 4: Journal mode, and report it

**Files:**
- Create: `src/kospex/db/journal.py`
- Modify: `src/kospex/db/health.py`, `src/kospex_cli.py` (`system-status`)
- Test: `tests/test_db_journal.py`, `tests/test_db_health.py`

**Interfaces:**
- Produces:
  - `class DatabaseInUse(Exception)`
  - `journal_mode(conn: sqlite3.Connection) -> str`
  - `switch_journal_mode(conn: sqlite3.Connection, mode: str) -> str` — commits first; raises `DatabaseInUse` if SQLite raises "locked"/"busy" **or** reports a different mode afterwards
  - `db_status()["journal_mode"]`: `str`, or `None` when there is no database

- [ ] **Step 1: Write the failing tests**

```python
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
```

In `tests/test_db_health.py`: assert `status["journal_mode"] is None` in `test_status_on_a_missing_db`, and `status["journal_mode"] in ("delete", "wal")` in `test_status_on_a_fresh_db_is_current`.

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_db_journal.py tests/test_db_health.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. In `system-status`, under "Database table version status", print `Journal mode:\t<mode>`, and when it is `delete`, `Reading can block writing. To change: kospex db journal-mode wal`.
- [ ] **Step 4:** Run again. Expected: all pass.
- [ ] **Step 5: Commit** — `feat: read and switch the database journal mode (#119)`

---

### Task 5: `kospex db status` and `kospex db backup`

**Files:**
- Modify: `src/kospex_cli.py` (new `@cli.group("db")`), `src/kospex_schema.py` (`LAST_BOOTSTRAP["was_empty"]`)
- Test: `tests/test_db_cli.py`

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces:
  - `LAST_BOOTSTRAP["was_empty"]: bool` — true when the file did not exist or had no tables before `connect_or_create_kospex_db()` ran (check `os.path.isfile` before `Database()`, then `SELECT 1 FROM sqlite_master LIMIT 1`). Narrower than `created`.
  - `kospex_cli._configured_db() -> Path`: `HabitatConfig.get_instance().db_path`; if it is not a file or `was_empty`, print `No database at PATH.` to stderr and exit 1.

Rules from the spec: neither command requires migrations to be current. `status` prints path, size, `-wal` size, SQLite version, journal mode with the switch hint, schema version and pending count, repository count, free disk, managed backups (count, total size, age of newest), unmanaged files (count and total size, "not managed by kospex"). `backup` prints the database path and repository count, then in `delete` mode `Writes will wait, and may fail, until the backup finishes.`, then `Ctrl-C takes effect once the copy step ends.`, then path, size and seconds. Repository count is `SELECT COUNT(*) FROM repos`, shown as `-` if that fails.

`-list`, `-prune` and taking a backup are exclusive; `-keep` and `-apply` need `-prune`, and `-prune` needs `-keep`; `-out` and `-label` only apply to taking a backup. Each violation is a `click.UsageError`. `-keep` is `click.IntRange(min=1)`.

- [ ] **Step 1: Write the failing tests**

```python
import sqlite3

import pytest
from click.testing import CliRunner

import kospex_schema as KospexSchema
from kospex.habitat_config import HabitatConfig


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("KOSPEX_HOME", str(tmp_path))
    monkeypatch.setenv("KOSPEX_DB", str(tmp_path / "kospex.db"))
    HabitatConfig.reset_instance()
    from kospex_cli import cli
    KospexSchema.connect_or_create_kospex_db().conn.close()
    monkeypatch.setitem(KospexSchema.LAST_BOOTSTRAP, "was_empty", False)
    return lambda *args: CliRunner().invoke(cli, ["db", *args])


def test_status(run, tmp_path):
    (tmp_path / "kospex.db.bak").write_bytes(b"x" * 10)
    result = run("status")
    assert result.exit_code == 0, result.output
    for text in (str(tmp_path / "kospex.db"), "Journal mode", sqlite3.sqlite_version,
                 "not managed"):
        assert text in result.output


def test_backup_then_list(run, tmp_path):
    result = run("backup", "-label", "first")
    assert result.exit_code == 0, result.output
    made = list((tmp_path / "backups").iterdir())
    assert len(made) == 1 and made[0].name.endswith("-first.db")
    assert made[0].name in run("backup", "-list").output


def test_prune_is_a_dry_run_without_apply(run, tmp_path):
    (tmp_path / "backups").mkdir()
    for day in (1, 2):
        (tmp_path / "backups" / f"kospex-2026110{day}-000000.db").write_bytes(b"x")
    old = tmp_path / "backups" / "kospex-20261101-000000.db"
    assert old.name in run("backup", "-prune", "-keep", "1").output and old.exists()
    assert run("backup", "-prune", "-keep", "1", "-apply").exit_code == 0 and not old.exists()


@pytest.mark.parametrize("args", [
    ["-list", "-prune"], ["-prune"], ["-keep", "1"], ["-apply"], ["-list", "-label", "x"],
    ["-prune", "-keep", "0"], ["-prune", "-keep", "-1"],
])
def test_bad_option_combinations(run, tmp_path, args):
    result = run("backup", *args)
    assert result.exit_code == 2, result.output
    assert not (tmp_path / "backups").exists()


def test_backups_is_a_file(run, tmp_path):
    (tmp_path / "backups").write_text("oops")
    result = run("backup")
    assert result.exit_code == 1 and "Traceback" not in result.output
    assert isinstance(result.exception, SystemExit)


@pytest.mark.parametrize("command", ["status", "backup"])
def test_a_database_this_run_created_counts_as_missing(run, monkeypatch, tmp_path, command):
    monkeypatch.setitem(KospexSchema.LAST_BOOTSTRAP, "was_empty", True)
    result = run(command)
    assert result.exit_code == 1 and "No database" in result.output
    assert not (tmp_path / "backups").exists()
```

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_db_cli.py -q`. Expected: FAIL, `No such command 'db'`.
- [ ] **Step 3:** Implement. `BackupError` becomes one stderr line and exit 1. Open the database for reading by path, and close it; do not use the module's `kospex` object here.
- [ ] **Step 4:** Run `PYTHONPATH=$PWD/src pytest tests/test_db_cli.py tests/test_db_health.py tests/test_kospex_schema.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** — `feat: kospex db status and backup (#119)`

---

### Task 6: `kospex db journal-mode`

**Files:**
- Modify: `src/kospex_cli.py`
- Test: `tests/test_db_cli.py`

**Interfaces:**
- Consumes: `_configured_db()`, `journal_mode`, `switch_journal_mode`, `DatabaseInUse`.

`kospex db journal-mode [wal|delete] [-apply]`. No mode: print the current one (`-apply` is then a usage error). Without `-apply`: say what would change, and for `wal` print the caveats (network filesystems; `-wal` and `-shm` files; `cp` is not a backup) and suggest `kospex db backup`. Already in that mode: say so, exit 0. In use: exit 1, naming kweb, `kospex-agent` and other kospex commands.

The CLI holds its own connection from import. If `kospex.kospex_db` is the configured file (compare `PRAGMA database_list` path with `os.path.samefile`), switch on `kospex.kospex_db.conn`; otherwise open a connection.

- [ ] **Step 1: Write the failing tests** (append). These run a real process, because the import-time connection is the point.

```python
import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def _kospex(tmp_path, *args):
    env = {**os.environ, "KOSPEX_HOME": str(tmp_path), "KOSPEX_DB": str(tmp_path / "kospex.db"),
           "PYTHONPATH": str(SRC)}
    return subprocess.run([sys.executable, "-c", "from kospex_cli import cli; cli()", *args],
                          env=env, capture_output=True, text=True, errors="replace")


def _mode(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()


def test_journal_mode_round_trip(tmp_path):
    _kospex(tmp_path, "system-status")  # creates the database
    db = tmp_path / "kospex.db"
    for mode in ("delete", "wal", "delete"):
        done = _kospex(tmp_path, "db", "journal-mode", mode, "-apply")
        assert done.returncode == 0, done.stdout + done.stderr
        assert _mode(db) == mode
    dry = _kospex(tmp_path, "db", "journal-mode", "wal")
    assert dry.returncode == 0 and "kospex db backup" in dry.stdout
    assert _mode(db) == "delete"
    assert "delete" in _kospex(tmp_path, "db", "journal-mode").stdout


def test_journal_mode_while_in_use(tmp_path):
    _kospex(tmp_path, "system-status")
    db = tmp_path / "kospex.db"
    _kospex(tmp_path, "db", "journal-mode", "wal", "-apply")
    other = sqlite3.connect(db)
    other.execute("SELECT COUNT(*) FROM repos").fetchall()
    done = _kospex(tmp_path, "db", "journal-mode", "delete", "-apply")
    other.close()
    assert done.returncode == 1 and "kweb" in done.stderr
    assert _mode(db) == "wal"
```

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_db_cli.py -q`. Expected: the two new tests FAIL, no such command `journal-mode`.
- [ ] **Step 3:** Implement. Use `click.Choice(["wal", "delete"])`.
- [ ] **Step 4:** Run again. Expected: all pass.
- [ ] **Step 5: Commit** — `feat: kospex db journal-mode (#119)`

---

### Task 7: New databases use WAL

**Files:**
- Modify: `src/kospex_schema.py` (`connect_or_create_kospex_db`)
- Test: `tests/test_kospex_schema.py`

**Interfaces:**
- Consumes: the `was_empty` local from Task 5.

When `was_empty`, run `PRAGMA journal_mode=wal` before any `CREATE TABLE`, and carry on if it raises `sqlite3.OperationalError` or returns another mode. Otherwise never touch the mode.

- [ ] **Step 1: Write the failing tests**

```python
def _mode_after_connect(tmp_path, monkeypatch, prepare=None):
    import sqlite3
    from kospex.habitat_config import HabitatConfig
    monkeypatch.setenv("KOSPEX_HOME", str(tmp_path))
    monkeypatch.setenv("KOSPEX_DB", str(tmp_path / "kospex.db"))
    HabitatConfig.reset_instance()
    if prepare:
        conn = sqlite3.connect(tmp_path / "kospex.db")
        conn.executescript(prepare)
        conn.close()
    db = KospexSchema.connect_or_create_kospex_db()
    return db.conn.execute("PRAGMA journal_mode").fetchone()[0]


def test_a_new_db_is_wal(tmp_path, monkeypatch):
    assert _mode_after_connect(tmp_path, monkeypatch) == "wal"


def test_a_file_with_no_tables_becomes_wal(tmp_path, monkeypatch):
    (tmp_path / "kospex.db").touch()
    assert _mode_after_connect(tmp_path, monkeypatch) == "wal"


def test_a_file_with_tables_but_no_config_keeps_its_mode(tmp_path, monkeypatch):
    assert _mode_after_connect(tmp_path, monkeypatch, "CREATE TABLE mine (n);") == "delete"


def test_an_existing_delete_db_stays_delete(tmp_path, monkeypatch):
    assert _mode_after_connect(tmp_path, monkeypatch) == "wal"
    import sqlite3
    conn = sqlite3.connect(tmp_path / "kospex.db")
    conn.execute("PRAGMA journal_mode=delete").fetchone()
    conn.close()
    db = KospexSchema.connect_or_create_kospex_db()
    assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
```

In the last test, drop the first connection (`del`, or have the helper close it) before switching, or the switch is refused.

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_kospex_schema.py -q`. Expected: the two "wal" tests and the last one FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4: Run everything**, with a kweb on a free port from this worktree so the web tests are not skipped (see CLAUDE.md and the pytest base-URL override).

Run: `PYTHONPATH=$PWD/src pytest -q -rs`
Expected: no failures; report the skip count. A test that copies or compares database files and now sees `-wal`/`-shm` is fixed in the test only if the behaviour is intended.

- [ ] **Step 5: Commit** — `feat: new databases use WAL (#119)`

---

### Task 8: Documentation

**Files:**
- Create: `docs/database.md`
- Modify: `docs/sitemap.xml`, `docs/index.md`, `docs/configuration.md`, `docs/refreshing-data.md`, `docs/kospex-cache-queries.md`, `CHANGELOG.md`, `CLAUDE.md`, `src/kospex_cli.py` (`upgrade-db` warning)

- [ ] **Step 1: `docs/database.md`**, front matter and style as `docs/configuration.md`. Cover the three commands with examples; the backup folder and naming; restoring by hand (stop everything, delete the old `-wal`, `-shm`, `-journal`, put the backup in place, switch to WAL again); and every caveat in the spec's "WAL caveats" and the SQLite WAL-reset bug with its fixed versions (3.51.3, 3.50.7, 3.44.6). Say that WAL still allows one writer at a time.
- [ ] **Step 2:** Replace the `cp` advice: `refreshing-data.md` (three "Back up first" places) with `kospex db backup`; `kospex-cache-queries.md` step 1 with `kospex db backup -label pre-cache-clear`; `configuration.md`'s experiment with `kospex db backup -out /tmp/copy.db`, and add the backup folder to its "Where kospex keeps things" table.
- [ ] **Step 3:** Change the `upgrade-db` line to `WARNING: backup your database before performing ANY upgrade.` followed by `Run: kospex db backup`. The existing test asserts the first line.
- [ ] **Step 4:** CHANGELOG under `## Unreleased`: the three commands, new databases use WAL and existing ones don't change, and the fix to read-then-write transactions. Add the commands to CLAUDE.md's "Database Operations". Add the page to `sitemap.xml` and link it from `index.md`.
- [ ] **Step 5:** Run `PYTHONPATH=$PWD/src pytest tests/test_kospex_cli_upgrade_db.py -q` (expected: pass) and `grep -rn "cp .*kospex\.db" docs` (expected: no output).
- [ ] **Step 6: Commit** — `docs: kospex db status, backup and WAL (#119)`

---

## Known limit, not addressed here

`refresh_developer_stats()` now holds the write lock while it aggregates. On a very large repo that could pass 5 seconds, and another writer would then get `database is locked`.
