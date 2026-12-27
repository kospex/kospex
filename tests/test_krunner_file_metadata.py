"""`krunner file-metadata`: a required scope, and a `-force` that forces (#575).

The scope rule matches `krunner key-person` and `kospex rebuild`: exactly one of
REPO_ID / -all / -org / -server, so a rebuild never runs over the whole estate by
accident. With no scope the command shows its help and does nothing.

`-force` rebuilds a repo whatever its HEAD and the panopticas / scc versions say.
It used to delete a few rows and then skip the rebuild, because the flag was
never passed to Kospex.file_metadata().
"""
import subprocess

import pytest
from click.testing import CliRunner

import kospex_schema as KospexSchema
from kospex_core import panopticas_version, scc_version
from kospex_query import KospexQuery

REPOS = {
    "github.com~acme~api": ("github.com", "acme", "api"),
    "github.com~acme~web": ("github.com", "acme", "web"),
    "gitlab.com~beta~svc": ("gitlab.com", "beta", "svc"),
}


@pytest.fixture
def db(tmp_path, monkeypatch):
    from kospex.habitat_config import HabitatConfig

    home = tmp_path / "kospex_home"
    home.mkdir()
    monkeypatch.setenv("KOSPEX_HOME", str(home))
    monkeypatch.setenv("KOSPEX_DB", str(home / "kospex.db"))
    HabitatConfig.reset_instance()
    db = KospexSchema.connect_or_create_kospex_db()
    for repo_id, (server, owner, repo) in REPOS.items():
        clone = tmp_path / "clones" / repo
        clone.mkdir(parents=True)
        db["repos"].insert({"_repo_id": repo_id, "_git_server": server, "_git_owner": owner,
                            "_git_repo": repo, "file_path": str(clone)})
    return db


@pytest.fixture
def krunner(db, monkeypatch):
    import krunner as krunner_module
    monkeypatch.setattr(krunner_module.kospex, "kospex_db", db)
    monkeypatch.setattr(krunner_module.kospex, "kospex_query", KospexQuery(kospex_db=db))
    return krunner_module


@pytest.fixture
def calls(krunner, monkeypatch):
    """Replace the rebuild with a recorder: (clone directory name, force)."""
    seen = []

    def fake(path, force=None, skip_last_commit=None):
        seen.append((path.rsplit("/", 1)[-1], force))
        return [{"row": 1}]

    monkeypatch.setattr(krunner.kospex, "file_metadata", fake)
    return seen


def _invoke(krunner, *args):
    return CliRunner().invoke(krunner.cli, ["file-metadata", *args])


# --- scope --------------------------------------------------------------------------

def test_no_scope_shows_the_help_and_rebuilds_nothing(krunner, calls):
    result = _invoke(krunner, )
    assert result.exit_code == 2
    assert "Usage:" in result.output
    # The help names the scope options, so the reader can see what to give.
    assert "-all" in result.output and "-org" in result.output and "-server" in result.output
    assert "-force" in result.output
    assert calls == []


def test_force_alone_is_still_no_scope(krunner, calls):
    result = _invoke(krunner, "-force")
    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert calls == []


def test_two_scopes_are_refused(krunner, calls):
    result = _invoke(krunner, "-all", "-server", "github.com")
    assert result.exit_code == 2
    assert calls == []


@pytest.mark.parametrize("value,hint", [
    ("github.com", "-server github.com"),
    ("github.com~acme", "-org github.com~acme"),
])
def test_positional_server_or_org_gets_a_hint(krunner, calls, value, hint):
    result = _invoke(krunner, value)
    assert result.exit_code == 2
    assert hint in result.output
    assert calls == []


def test_unknown_repo_id_is_an_error(krunner, calls):
    result = _invoke(krunner, "github.com~acme~nope")
    assert result.exit_code == 2
    assert "not a repo_id in the kospex DB" in result.output
    assert calls == []


@pytest.mark.parametrize("args,expected", [
    (["-all"], {"api", "web", "svc"}),
    (["github.com~acme~web"], {"web"}),
    (["-org", "github.com~acme"], {"api", "web"}),
    (["-server", "gitlab.com"], {"svc"}),
])
def test_each_scope_picks_its_repos(krunner, calls, args, expected):
    result = _invoke(krunner, *args)
    assert result.exit_code == 0, result.output
    assert {name for name, _ in calls} == expected


# --- -force --------------------------------------------------------------------------

def test_force_is_passed_to_the_rebuild(krunner, calls):
    assert _invoke(krunner, "-force", "-all").exit_code == 0
    assert [force for _, force in calls] == [True, True, True]


def test_without_force_the_rebuild_is_not_forced(krunner, calls):
    assert _invoke(krunner, "-all").exit_code == 0
    assert all(not force for _, force in calls)


# --- one repo failing does not stop the run -----------------------------------------

def test_a_failing_repo_is_reported_and_the_rest_run(krunner, monkeypatch):
    seen = []

    def flaky(path, force=None, skip_last_commit=None):
        name = path.rsplit("/", 1)[-1]
        seen.append(name)
        if name == "web":
            raise RuntimeError("boom")
        return [{"row": 1}]

    monkeypatch.setattr(krunner.kospex, "file_metadata", flaky)
    result = _invoke(krunner, "-all")
    assert result.exit_code == 0
    assert sorted(seen) == ["api", "svc", "web"]
    assert "boom" in result.output
    assert "1 failed" in result.output


def test_strict_exits_non_zero_when_a_repo_failed(krunner, monkeypatch):
    def always_fails(path, force=None, skip_last_commit=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(krunner.kospex, "file_metadata", always_fails)
    assert _invoke(krunner, "-all").exit_code == 0
    assert _invoke(krunner, "-all", "-strict").exit_code == 1


def test_a_missing_clone_is_reported_not_fatal(krunner, calls, db, tmp_path):
    db.execute("UPDATE repos SET file_path = ? WHERE _repo_id = 'github.com~acme~api'",
               [str(tmp_path / "gone")])
    result = _invoke(krunner, "-all")
    assert result.exit_code == 0
    assert {name for name, _ in calls} == {"web", "svc"}
    assert "1 failed" in result.output


def test_summary_counts_rebuilt_and_up_to_date(krunner, monkeypatch):
    # Kospex.file_metadata() returns no rows for a repo it skipped as up to date.
    def mixed(path, force=None, skip_last_commit=None):
        return [] if path.endswith("web") else [{"row": 1}]

    monkeypatch.setattr(krunner.kospex, "file_metadata", mixed)
    result = _invoke(krunner, "-all")
    assert "2 rebuilt" in result.output
    assert "1 up to date" in result.output


# --- the real rebuild ----------------------------------------------------------------

def _git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


@pytest.fixture
def real_repo(db, tmp_path):
    """A real clone, recorded as already synced with this HEAD and these tool versions."""
    clone = tmp_path / "real" / "web"
    clone.mkdir(parents=True)
    _git(clone, "init", "-q")
    _git(clone, "remote", "add", "origin", "https://github.com/acme/web")
    (clone / "app.py").write_text("print('hi')\n")
    _git(clone, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", ".")
    _git(clone, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "one")
    head = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    db.execute("UPDATE repos SET file_path = ?, last_sync_hash = ?, last_panopticas_version = ?, "
               "last_scc_version = ? WHERE _repo_id = 'github.com~acme~web'",
               [str(clone), head, panopticas_version(), scc_version()])
    db.conn.commit()
    return "github.com~acme~web"


def _rows(db, repo_id):
    return db.execute("SELECT COUNT(*) FROM file_metadata WHERE _repo_id = ?", [repo_id]).fetchone()[0]


def test_an_up_to_date_repo_is_skipped_without_force(krunner, db, real_repo):
    result = _invoke(krunner, real_repo)
    assert result.exit_code == 0, result.output
    assert "up to date" in result.output
    assert _rows(db, real_repo) == 0


def test_force_rebuilds_a_repo_that_is_up_to_date(krunner, db, real_repo):
    result = _invoke(krunner, "-force", real_repo)
    assert result.exit_code == 0, result.output
    assert _rows(db, real_repo) >= 1


# --- the output says why a repo was rebuilt or skipped ----------------------------------

def test_a_skip_says_what_matched(krunner, db, real_repo):
    result = _invoke(krunner, real_repo)
    assert f"file_metadata for {real_repo}: up to date: HEAD " in result.output
    assert "unchanged since the last rebuild" in result.output


def test_a_rebuild_lists_every_reason_on_one_line(krunner, db, real_repo):
    db.execute("UPDATE repos SET last_sync_hash = 'deadbeefcafe', last_panopticas_version = '0.0.1', "
               "last_scc_version = '0.0.2' WHERE _repo_id = ?", [real_repo])
    db.conn.commit()
    result = _invoke(krunner, real_repo)
    assert result.exit_code == 0, result.output
    line = next(l for l in result.output.splitlines() if l.startswith(f"Rebuilding file_metadata for {real_repo}:"))
    assert "HEAD changed (deadbee -> " in line
    assert "panopticas version changed (0.0.1 -> " in line
    assert "scc version changed (0.0.2 -> " in line
    assert _rows(db, real_repo) >= 1


def test_force_says_so(krunner, db, real_repo):
    result = _invoke(krunner, "-force", real_repo)
    assert f"Rebuilding file_metadata for {real_repo}: force requested" in result.output


# --- the log records why, for a run nobody watched --------------------------------------
#
# An unattended -all run scrolls its console away. kospex.log carries the reason for
# every repo (a rebuild and a skip), and krunner.log carries one line per repo and the
# summary, so the run can be read afterwards.

def _messages(caplog, logger):
    return [r.getMessage() for r in caplog.records if r.name == logger]


def test_a_skip_reason_is_logged(krunner, db, real_repo, caplog):
    with caplog.at_level("INFO"):
        _invoke(krunner, real_repo)
    assert any(m.startswith(f"file_metadata skipped for {real_repo}: up to date: HEAD ")
               for m in _messages(caplog, "kospex"))


def test_a_rebuild_reason_is_logged(krunner, db, real_repo, caplog):
    db.execute("UPDATE repos SET last_panopticas_version = '0.0.1' WHERE _repo_id = ?", [real_repo])
    db.conn.commit()
    with caplog.at_level("INFO"):
        _invoke(krunner, real_repo)
    assert any(m.startswith(f"file_metadata rebuild for {real_repo}: panopticas version changed (0.0.1 -> ")
               for m in _messages(caplog, "kospex"))


def test_krunner_logs_one_line_per_repo_and_a_summary(krunner, calls, caplog):
    with caplog.at_level("INFO"):
        assert _invoke(krunner, "-all").exit_code == 0
    got = _messages(caplog, "krunner")
    assert sum(m.startswith("file-metadata github.com~acme~api: rebuilt") for m in got) == 1
    assert sum(m.startswith("file-metadata github.com~acme~web: rebuilt") for m in got) == 1
    assert "file-metadata: 3 rebuilt, 0 up to date, 0 failed of 3 repos" in got


def test_krunner_logs_a_skip_and_a_failure(krunner, monkeypatch, caplog):
    def mixed(path, force=None, skip_last_commit=None):
        if path.endswith("web"):
            raise RuntimeError("boom")
        return [] if path.endswith("api") else [{"row": 1}]

    monkeypatch.setattr(krunner.kospex, "file_metadata", mixed)
    with caplog.at_level("INFO"):
        _invoke(krunner, "-all")
    got = _messages(caplog, "krunner")
    assert any(m.startswith("file-metadata github.com~acme~api: up to date") for m in got)
    assert any("github.com~acme~web" in m and "boom" in m for m in got)
    assert "file-metadata: 1 rebuilt, 1 up to date, 1 failed of 3 repos" in got


def test_krunner_logs_the_scope_and_force(krunner, calls, caplog):
    with caplog.at_level("INFO"):
        _invoke(krunner, "-force", "-org", "github.com~acme")
    assert "file-metadata starting: 2 repos, -org github.com~acme, force" in _messages(caplog, "krunner")
