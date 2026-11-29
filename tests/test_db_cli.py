import os
import sqlite3
import subprocess
import sys
from pathlib import Path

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


@pytest.mark.parametrize("command", ["status", "backup"])
def test_a_read_error_is_shown_and_logged(run, tmp_path, caplog, command):
    conn = sqlite3.connect(tmp_path / "kospex.db")
    conn.execute("DROP TABLE repos")
    conn.close()
    result = run(command)
    assert result.exit_code == 0, result.output
    for text in ("Could not read the repository count", "no such table: repos"):
        assert text in result.stderr
        assert text in caplog.text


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


@pytest.mark.parametrize("mode, expected", [
    ("delete", ["Current mode: delete", "Reading can block writing.",
                "To see how to change to WAL mode run: kospex db journal-mode wal"]),
    ("wal", ["Current mode: wal",
             "To see how to change back to delete mode run: kospex db journal-mode delete"]),
])
def test_journal_mode_says_how_to_change_it(tmp_path, mode, expected):
    _kospex(tmp_path, "system-status")
    _kospex(tmp_path, "db", "journal-mode", mode, "-apply")
    done = _kospex(tmp_path, "db", "journal-mode")
    assert done.returncode == 0, done.stdout + done.stderr
    assert [line for line in done.stdout.splitlines() if line] == expected
    assert _mode(tmp_path / "kospex.db") == mode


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


@pytest.mark.parametrize("existing", [True, False])
def test_out_ending_in_a_slash_is_a_folder(run, tmp_path, existing):
    folder = tmp_path / "copies"
    if existing:
        folder.mkdir()
    result = run("backup", "-out", f"{folder}/")
    assert result.exit_code == 0, result.output
    assert folder.is_dir()
    made = list(folder.iterdir())
    assert len(made) == 1 and made[0].name.startswith("kospex-") and made[0].suffix == ".db"
