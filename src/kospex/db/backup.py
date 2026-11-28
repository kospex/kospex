"""Single-file backups of the kospex database, safe while it is in use.

Copying the database file is not a backup in WAL mode: committed rows can still
be in the -wal file. These functions take paths and print nothing.
"""
import os
import re
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path

BACKUP_DIR_NAME = "backups"
SIDECARS = ("-wal", "-shm", "-journal")
_LABEL = r"[A-Za-z0-9._-]{1,40}"
_TIME_FORMAT = "%Y%m%d-%H%M%S"
# sqlite3.SQLITE_BUSY and SQLITE_LOCKED, spelled out for the progress callback
_BLOCKED = (5, 6)


class BackupError(Exception):
    """Why a backup could not be done, as one line to show the user."""


def backup_dir(db_path: Path) -> Path:
    return Path(db_path).parent / BACKUP_DIR_NAME


def stem_for(db_path: Path) -> str:
    """The database's file name, without a trailing .db."""
    return Path(db_path).name.removesuffix(".db")


def target_for(db_path: Path, out: Path | None = None, label: str | None = None,
               now: datetime | None = None) -> Path:
    """Where a backup goes: the backup folder, or `out` (a file or a folder)."""
    if label is not None and not re.fullmatch(_LABEL, label):
        raise BackupError("A label is 1 to 40 characters from A-Z a-z 0-9 . _ -")
    name = f"{stem_for(db_path)}-{(now or datetime.now()).strftime(_TIME_FORMAT)}"
    name += f"-{label}.db" if label else ".db"
    if out is None:
        return backup_dir(db_path) / name
    out = Path(out)
    return out / name if out.is_dir() else out


def required_bytes(db_path: Path) -> int:
    """Free space wanted before copying: the database and its -wal, plus 10%."""
    paths = (Path(db_path), Path(f"{db_path}-wal"))
    return int(sum(p.stat().st_size for p in paths if p.exists()) * 1.1)


def take_backup(db_path: Path, target: Path, busy_limit: float = 60.0) -> Path:
    """Copy the database to `target` as one verified file, or leave nothing."""
    db_path, target = Path(db_path), Path(target)
    # Checked first: sqlite3.connect() would create a missing database
    if not db_path.is_file():
        raise BackupError(f"No database at {db_path}")
    _refuse_existing(target)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        needed = required_bytes(db_path)
        if shutil.disk_usage(target.parent).free < needed:
            raise BackupError(f"Not enough space in {target.parent}: "
                              f"{needed} bytes are needed")
        partial = Path(f"{target}.partial")
        # Private until it is given the database's own mode
        os.close(os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        try:
            _copy(db_path, partial, busy_limit)
            os.chmod(partial, db_path.stat().st_mode & 0o777)
            _refuse_existing(target)
            os.rename(partial, target)
        except BaseException:  # including Ctrl-C
            for suffix in ("", *SIDECARS):
                Path(f"{partial}{suffix}").unlink(missing_ok=True)
            raise
    except (OSError, sqlite3.Error) as exc:
        raise BackupError(f"Backup failed: {exc}") from exc
    return target


def _refuse_existing(target: Path):
    if os.path.lexists(target):
        raise BackupError(f"{target} already exists")


def _copy(db_path: Path, partial: Path, busy_limit: float):
    blocked_since = None

    def progress(status, remaining, total):
        # backup() retries a locked database forever; raising is the way out
        nonlocal blocked_since
        if status not in _BLOCKED:
            blocked_since = None
            return
        blocked_since = blocked_since or time.monotonic()
        if time.monotonic() - blocked_since > busy_limit:
            raise BackupError("The database stayed locked, so no backup was made.")

    source = sqlite3.connect(db_path, timeout=1)
    try:
        copy = sqlite3.connect(partial)
        try:
            source.backup(copy, progress=progress)
            # A copy of a WAL database is in WAL mode too; one file is wanted
            copy.execute("PRAGMA journal_mode=delete").fetchone()
            _verify(copy)
        finally:
            copy.close()
    finally:
        source.close()


def _verify(conn: sqlite3.Connection):
    if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise BackupError("The copy failed its integrity check, so it was removed.")
