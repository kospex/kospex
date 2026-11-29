"""The `kospex db` commands: status, backup and journal mode.

kospex_cli registers `db_group`, and puts its open database connection in
ctx.obj["db_conn"]. This module must not import kospex_cli, and kospex.db's
__init__ must not import this module.
"""
import os
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import click

import kospex_schema as KospexSchema
import kospex_utils as KospexUtils
from kospex.habitat_config import HabitatConfig


def _configured_db() -> Path:
    """The configured database, or exit 1 if there isn't one yet.

    The CLI creates a missing database at import, so one that was empty before
    this run counts as missing.
    """
    path = Path(HabitatConfig.get_instance().db_path)
    if not path.is_file() or KospexSchema.LAST_BOOTSTRAP["was_empty"]:
        raise click.ClickException(f"No database at {path}.")
    return path


def _file_size(size) -> str:
    for unit in ("bytes", "KB", "MB"):
        if size < 1000:
            return f"{size:.0f} {unit}"
        size /= 1000
    return f"{size:.1f} GB"


def _age(taken) -> str:
    seconds = max((datetime.now() - taken).total_seconds(), 0)
    if seconds < 3600:
        return f"{seconds // 60:.0f} minutes"
    if seconds < 86400:
        return f"{seconds // 3600:.0f} hours"
    return f"{seconds // 86400:.0f} days"


def _mode_and_repos(path):
    """(journal mode, repository count), each None if it can't be read."""
    from kospex.db.journal import journal_mode

    mode = repos = None
    conn = sqlite3.connect(path)
    try:
        mode = journal_mode(conn)
        repos = conn.execute(f"SELECT COUNT(*) FROM {KospexSchema.TBL_REPOS}").fetchone()[0]
    except sqlite3.Error as exc:
        # Shown but not fatal: the rest of the status, or the backup, still works
        what = "journal mode" if mode is None else "repository count"
        message = f"Could not read the {what} from {path}: {exc}"
        KospexUtils.get_kospex_logger("kospex").error(message)
        click.echo(f"Error: {message}", err=True)
    finally:
        conn.close()
    return mode, repos


@click.group("db")
def db_group():
    """Status and backups of the kospex database."""


@db_group.command("status")
def db_status_command():
    """Show the state of the database and its backups."""
    from kospex.db import backup as db_backup
    from kospex.db.health import db_status

    path = _configured_db()
    try:
        info = db_status()
    except sqlite3.Error as exc:
        raise click.ClickException(f"Could not read {path}: {exc}")
    mode, repos = _mode_and_repos(path)
    wal = Path(f"{path}-wal")
    backups = db_backup.list_backups(path)
    others = db_backup.unmanaged_files(path)
    click.echo("")
    click.echo(f"Database:       {path}")
    click.echo(f"Size:           {_file_size(path.stat().st_size)}")
    if wal.is_file():
        click.echo(f"WAL file:       {_file_size(wal.stat().st_size)}")
    click.echo(f"SQLite:         {sqlite3.sqlite_version}\n")
    click.echo(f"Journal mode:   {mode or '-'}")
    if mode == "delete":
        click.echo("\n                Reading can block writing.")
        click.echo("                To change: ")
        click.echo("                kospex db journal-mode wal\n")
    click.echo(f"Schema version: {info['version']} ({info['pending_count']} migration(s) pending)")
    click.echo(f"Repositories:   {'-' if repos is None else repos}")
    click.echo(f"Free disk:      {_file_size(shutil.disk_usage(path.parent).free)}")
    summary = f"{len(backups)} in {db_backup.backup_dir(path)}"
    if backups:
        summary += (f", {_file_size(sum(b.size for b in backups))}, "
                    f"newest {_age(backups[0].taken)} old")
    click.echo(f"Backups:        {summary}")
    if others:
        click.echo(f"Other copies:   {len(others)} file(s) beside the database, "
                   f"{_file_size(sum(p.stat().st_size for p in others))}, not managed by kospex")
    click.echo("")


@db_group.command("backup")
@click.option("-out", type=click.Path(), help="A file, or a folder to put it in.")
@click.option("-label", help="Why it was taken. Labelled backups are never pruned.")
@click.option("-list", "show_list", is_flag=True, help="List the backups.")
@click.option("-prune", is_flag=True, help="Delete old unlabelled backups (see -keep).")
@click.option("-keep", type=click.IntRange(min=1), help="How many unlabelled backups -prune keeps.")
@click.option("-apply", "apply_", is_flag=True, help="Delete what -prune lists.")
def db_backup_command(out, label, show_list, prune, keep, apply_):
    """Take a verified, single-file backup, safe while kospex is running.

    Backups go in the backups folder beside the database unless -out is given.
    """
    from kospex.db import backup as db_backup

    if show_list and prune:
        raise click.UsageError("-list and -prune are separate actions.")
    if (show_list or prune) and (out is not None or label is not None):
        raise click.UsageError("-out and -label only apply when taking a backup.")
    if not prune and (keep is not None or apply_):
        raise click.UsageError("-keep and -apply need -prune.")
    if prune and keep is None:
        raise click.UsageError("-prune needs -keep N.")

    path = _configured_db()
    try:
        if show_list:
            _list_backups(path)
        elif prune:
            _prune_backups(path, keep, apply_)
        else:
            _take_backup(path, out, label)
    except db_backup.BackupError as exc:
        raise click.ClickException(str(exc))


def _list_backups(path):
    from kospex.db import backup as db_backup

    backups = db_backup.list_backups(path)
    if not backups:
        click.echo(f"No backups in {db_backup.backup_dir(path)}")
    for item in backups:
        line = f"{item.path.name}  {_file_size(item.size)}  {_age(item.taken)} old"
        click.echo(f"{line}  {item.label}" if item.label else line)


def _prune_backups(path, keep, apply_):
    from kospex.db import backup as db_backup

    doomed = db_backup.prune_candidates(path, keep)
    if not doomed:
        click.echo("Nothing to prune.")
        return
    for item in doomed:
        if apply_:
            item.path.unlink(missing_ok=True)
        click.echo(f"{'Deleted' if apply_ else 'Would delete'}: {item.path}")
    if not apply_:
        click.echo("Add -apply to delete them.")


def _take_backup(path, out, label):
    from kospex.db import backup as db_backup

    target = db_backup.target_for(path, out=out, label=label)
    mode, repos = _mode_and_repos(path)
    click.echo(f"Database: {path} ({'-' if repos is None else repos} repositories)")
    if mode == "delete":
        click.echo("Writes will wait, and may fail, until the backup finishes.")
    click.echo("Ctrl-C takes effect once the copy step ends.")
    started = time.monotonic()
    db_backup.take_backup(path, target)
    click.echo(f"Backup: {target} ({_file_size(target.stat().st_size)}, "
               f"{time.monotonic() - started:.1f}s)")


_WAL_CAVEATS = """WAL lets reading and writing happen at the same time. One writer at a time.
Before switching:
  - It does not work on network filesystems (NFS, SMB).
  - kospex.db-wal and kospex.db-shm sit beside the database and are part of it.
  - Copying the database file alone (cp) is not a backup. Use kospex db backup.
  - Take a backup first: kospex db backup"""


def _connection_to(path):
    """A connection to `path`, and whether the caller should close it.

    The kospex CLI has held a connection since import, and switching the mode on
    any other connection would be blocked by it. It passes that one in the context.
    """
    own = click.get_current_context().obj["db_conn"]
    file = own.execute("PRAGMA database_list").fetchone()[2]
    if file and os.path.exists(file) and os.path.samefile(file, path):
        return own, False
    return sqlite3.connect(path), True


@db_group.command("journal-mode")
@click.argument("mode", required=False, type=click.Choice(["wal", "delete"]))
@click.option("-apply", "apply_", is_flag=True, help="Make the change.")
def db_journal_mode_command(mode, apply_):
    """Show the journal mode, or switch it to MODE (wal or delete).

    Without -apply it only says what would change.
    """
    from kospex.db.journal import DatabaseInUse, journal_mode, switch_journal_mode

    click.echo()

    if apply_ and not mode:
        raise click.UsageError("-apply needs a mode: wal or delete.")
    path = _configured_db()
    conn, close = _connection_to(path)
    try:
        current = journal_mode(conn)
        if not mode:
            click.echo(f"Current mode: {current}")
            if current == "wal":
                click.echo("\nTo see how to change back to delete mode run: "
                           "kospex db journal-mode delete")
            else:
                if current == "delete":
                    click.echo("Reading can block writing.")
                click.echo("\nTo see how to change to WAL mode run: kospex db journal-mode wal")
        elif mode == current:
            click.echo(f"Already in {mode} mode.")
        elif apply_:
            switch_journal_mode(conn, mode)
            click.echo(f"Journal mode is now {mode}: {path}")
        else:
            click.echo(f"Would change the journal mode of {path} from {current} to {mode}.")
            if mode == "wal":
                click.echo(_WAL_CAVEATS)
            else:
                click.echo("Reading will be able to block writing again.")
            click.echo(f"Add -apply to change it: kospex db journal-mode {mode} -apply")
    except DatabaseInUse:
        raise click.ClickException(
            "The database is in use, so the mode was not changed. Stop kweb, "
            "kospex-agent and other kospex commands, then try again.")
    except sqlite3.Error as exc:
        raise click.ClickException(f"Could not use {path}: {exc}")
    finally:
        if close:
            conn.close()

    click.echo()
