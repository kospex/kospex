"""kgit integrity: does the clone follow its remote, and does the DB match the clone.

Everything runs against real git repositories under tmp_path, with a bare repo as
the remote, so each finding comes from git rather than from a stand-in.
"""

import os
import shlex
import sqlite3
import subprocess

import pytest
from click.testing import CliRunner

from kospex import integrity

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
}

REMOTE = "git@example.com:acme/app.git"
REPO_ID = "example.com~acme~app"


def git(cwd, *args, date=None):
    env = {**os.environ, **_GIT_ENV}
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True,
        env=env, text=True, errors="replace",
    ).stdout.strip()


def commit(repo, message, date):
    git(repo, "commit", "-q", "--allow-empty", "-m", message, date=date)
    return git(repo, "rev-parse", "HEAD")


class World:
    """A bare remote, a `work` repo that pushes to it, and kospex's `clone`."""

    def __init__(self, root):
        self.bare = root / "remote.git"
        self.work = root / "work"
        self.clone = root / "clone"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(self.bare)], check=True)
        self.ssh = root / "ssh"
        self.ssh.write_text(f"#!/bin/sh\nexec git-upload-pack {shlex.quote(str(self.bare))}\n")
        self.ssh.chmod(0o755)
        subprocess.run(["git", "clone", "-q", str(self.bare), str(self.work)], check=True,
                       capture_output=True)
        commit(self.work, "one", "2026-01-01T00:00:00Z")
        git(self.work, "push", "-q", "origin", "HEAD:master")
        subprocess.run(["git", "clone", "-q", str(self.bare), str(self.clone)], check=True)
        # A URL kospex can read an id from, served from the bare repo
        git(self.clone, "remote", "set-url", "origin", REMOTE)
        git(self.clone, "config", "core.sshCommand", str(self.ssh))
        git(self.clone, "config", "ssh.variant", "ssh")
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE commits (_repo_id TEXT, hash TEXT, parents INTEGER)")
        self.store(*git(self.clone, "rev-list", "HEAD").split())
        self.since = "2026-01-01T00:00:00Z"

    def store(self, *hashes, parents=1):
        self.db.executemany(
            "INSERT INTO commits VALUES (?, ?, ?)", [(REPO_ID, h, parents) for h in hashes]
        )

    def push(self, message, date, ref="master"):
        sha = commit(self.work, message, date)
        git(self.work, "push", "-q", "origin", f"HEAD:{ref}")
        return sha

    def rename_default(self, new, keep_old=False):
        git(self.bare, "branch", "-m", "master", new)
        git(self.bare, "symbolic-ref", "HEAD", f"refs/heads/{new}")
        if keep_old:
            git(self.bare, "branch", "master", new)

    def check(self, **kwargs):
        repo = {"_repo_id": REPO_ID, "file_path": str(self.clone)}
        return {f.code: f for f in integrity.check_repo(self.db, repo, self.since, **kwargs)}


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_a_healthy_repo_has_no_findings(world):
    assert world.check() == {}


# --- clone to database ---------------------------------------------------------

def test_an_older_commit_a_normal_sync_would_skip_is_lost(world):
    commit(world.clone, "older", "2025-06-01T00:00:00Z")
    newest = commit(world.clone, "newest", "2026-03-01T00:00:00Z")
    world.store(newest)
    world.since = "2026-03-01T00:00:00Z"

    findings = world.check(offline=True)

    assert "git 3, synced 2" in findings["LOST"].message
    assert "1 commit a normal sync will skip" in findings["LOST"].message
    assert "NOT SYNCED" not in findings


def test_a_commit_newer_than_the_last_stored_one_is_only_not_synced(world):
    commit(world.clone, "new", "2026-03-01T00:00:00Z")

    findings = world.check(offline=True)

    assert findings["NOT SYNCED"].message == (
        "1 commit in the clone isn't in the database yet; the next sync will add it")
    assert "LOST" not in findings
    assert not findings["NOT SYNCED"].needs_attention


def test_lost_is_reported_when_the_counts_match(world):
    commit(world.clone, "older", "2025-06-01T00:00:00Z")
    newest = commit(world.clone, "newest", "2026-03-01T00:00:00Z")
    world.store(newest, "f" * 40)  # 3 in git, 3 stored
    world.since = "2026-03-01T00:00:00Z"

    findings = world.check(offline=True)

    assert "LOST" in findings
    assert "1 stored commit " in findings["NOT IN HEAD"].message


def test_a_repo_that_was_never_synced_is_not_synced_rather_than_lost(world):
    world.db.execute("DELETE FROM commits")
    world.since = None

    findings = world.check(offline=True)

    assert "NOT SYNCED" in findings
    assert "LOST" not in findings


def test_rows_from_an_older_kospex_are_old_data(world):
    world.db.execute("UPDATE commits SET parents = NULL")

    assert "1 commit " in world.check(offline=True)["OLD DATA"].message


# --- remote to clone -----------------------------------------------------------

@pytest.mark.parametrize("name", ["main", "integration"])
def test_a_deleted_tracked_branch_is_gone_and_names_the_new_default(world, name):
    world.rename_default(name)

    finding = world.check()["GONE"]

    assert "'master'" in finding.message and f"'{name}'" in finding.message
    assert any(f"switch {name}" in line for line in finding.fixes)


def test_a_kept_old_branch_is_reported_as_not_the_default(world):
    world.rename_default("integration", keep_old=True)

    findings = world.check()

    assert "on 'master'; default is 'integration'" in findings["BRANCH"].message
    assert "GONE" not in findings


def test_offline_does_not_ask_the_remote(world):
    world.rename_default("integration")

    assert world.check(offline=True) == {}


def test_commits_the_clone_has_not_pulled_are_behind(world):
    world.push("two", "2026-02-01T00:00:00Z")

    findings = world.check()

    assert set(findings) == {"BEHIND"}
    assert not findings["BEHIND"].needs_attention


def test_local_commits_are_reported(world):
    sha = commit(world.clone, "mine", "2026-03-01T00:00:00Z")
    world.store(sha)

    findings = world.check()

    assert "1 commit " in findings["LOCAL"].message
    assert "BEHIND" not in findings


def test_a_diverged_clone_is_not_told_to_pull(world):
    world.push("theirs", "2026-02-01T00:00:00Z")
    world.store(commit(world.clone, "mine", "2026-03-01T00:00:00Z"))

    findings = world.check()

    assert findings["LOCAL"].needs_attention
    assert findings["BEHIND"].fixes == ()
    assert "a fast-forward pull will fail" in findings["BEHIND"].message


def test_an_unreachable_remote_is_not_checked_rather_than_ok(world):
    world.bare.rename(world.bare.with_name("moved-away.git"))

    finding = world.check()["NOT CHECKED"]

    assert finding.needs_attention
    assert "\n" not in finding.message


def test_a_detached_head(world):
    git(world.clone, "checkout", "-q", "--detach")

    assert "DETACHED" in world.check()


def test_a_branch_that_tracks_nothing(world):
    git(world.clone, "switch", "-q", "-c", "mine")

    assert "NO UPSTREAM" in world.check()


def test_a_shallow_clone(world, tmp_path):
    world.push("two", "2026-02-01T00:00:00Z")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", world.bare.as_uri(), str(shallow)],
                   check=True, capture_output=True)
    world.clone = shallow

    assert "SHALLOW" in world.check(offline=True)


def test_a_missing_clone(world, tmp_path):
    world.clone = tmp_path / "nowhere"

    assert set(world.check()) == {"NO CLONE"}


def test_paths_and_branch_names_are_quoted_in_commands(world, tmp_path):
    spaced = tmp_path / "my clone"
    world.clone.rename(spaced)
    world.clone = spaced
    world.rename_default("a;b")

    fixes = world.check()["GONE"].fixes

    assert any(shlex.quote(str(spaced)) in line for line in fixes)
    assert any("switch 'a;b'" in line for line in fixes)


def test_checking_changes_nothing_in_the_clone(world):
    world.rename_default("main")
    before = git(world.clone, "for-each-ref")

    world.check()

    assert git(world.clone, "for-each-ref") == before


# --- names that must not become git options or lose work ----------------------

def test_a_default_branch_that_looks_like_an_option_gets_no_commands(world):
    git(world.bare, "update-ref", "refs/heads/--orphan=x", "master")
    git(world.bare, "symbolic-ref", "HEAD", "refs/heads/--orphan=x")

    finding = world.check()["BRANCH"]

    assert finding.fixes == ()
    assert "not a safe branch name" in finding.message


def test_detached_commits_on_no_branch_are_kept_before_switching(world):
    git(world.clone, "checkout", "-q", "--detach")
    sha = commit(world.clone, "detached work", "2026-03-01T00:00:00Z")
    world.store(sha)

    finding = world.check()["DETACHED"]

    assert "1 commit on no branch" in finding.message
    assert " branch kept-" in finding.fixes[0]
    assert " switch master" in finding.fixes[1]


def test_a_detached_head_with_nothing_to_lose_only_switches(world):
    git(world.clone, "checkout", "-q", "--detach")

    fixes = world.check()["DETACHED"].fixes

    assert len(fixes) == 1 and fixes[0].endswith(" switch master")


def test_an_origin_that_now_gives_another_repo_id_is_moved(world):
    git(world.clone, "remote", "set-url", "origin", "git@example.com:acme/app-renamed.git")
    commit(world.clone, "new", "2026-03-01T00:00:00Z")

    findings = world.check()

    assert "example.com~acme~app-renamed" in findings["MOVED"].message
    assert findings["MOVED"].needs_attention
    assert "NOT SYNCED" not in findings


def test_a_remote_that_names_no_default_is_not_checked(world):
    sha = git(world.bare, "rev-parse", "master")
    git(world.bare, "update-ref", "--no-deref", "HEAD", sha)

    findings = world.check()

    assert "names no default branch" in findings["NOT CHECKED"].message


def test_an_upstream_that_is_not_a_branch_is_not_reported_as_deleted(world):
    git(world.clone, "config", "branch.master.merge", "refs/tags/v1")

    findings = world.check()

    assert "NO UPSTREAM" in findings
    assert "GONE" not in findings


# --- history rewritten on the remote ------------------------------------------

def scrub(world, fetch=True):
    """Two commits reach the clone and the DB, then the remote drops them."""
    base = git(world.work, "rev-parse", "HEAD")
    world.push("secret", "2026-02-01T00:00:00Z")
    world.push("after", "2026-02-02T00:00:00Z")
    git(world.clone, "pull", "-q", "--ff-only")
    world.store(*git(world.clone, "rev-list", f"{base}..HEAD").split())
    git(world.work, "reset", "-q", "--hard", base)
    commit(world.work, "clean", "2026-02-03T00:00:00Z")
    git(world.work, "push", "-q", "--force", "origin", "HEAD:master")
    if fetch:
        git(world.clone, "fetch", "-q")


@pytest.mark.parametrize("offline", [True, False])
def test_a_fetched_rewrite_says_so_and_counts_the_stored_commits(world, offline):
    scrub(world)

    findings = world.check(offline=offline)

    message = findings["REWRITTEN"].message
    assert "dropped 2 commits" in message and "2 of them stored" in message
    assert findings["REWRITTEN"].needs_attention
    assert "LOCAL" not in findings
    assert not any("reset" in line for line in findings["REWRITTEN"].fixes)


def test_own_commits_are_counted_apart_from_dropped_ones(world):
    scrub(world)
    world.store(commit(world.clone, "mine", "2026-03-01T00:00:00Z"))

    findings = world.check(offline=True)

    assert "dropped 2 commits" in findings["REWRITTEN"].message
    assert "1 commit not on the tracked branch" in findings["LOCAL"].message


def test_ordinary_local_commits_are_not_a_rewrite(world):
    world.push("theirs", "2026-02-01T00:00:00Z")
    git(world.clone, "pull", "-q", "--ff-only")
    world.store(commit(world.clone, "mine", "2026-03-01T00:00:00Z"))

    assert "REWRITTEN" not in world.check(offline=True)


# --- a checkout that has to be fixed before any re-sync ------------------------

def old_rows_on_a_tag(world):
    world.db.execute("UPDATE commits SET parents = NULL")
    git(world.clone, "tag", "v1")
    world.store(commit(world.clone, "later", "2026-02-01T00:00:00Z"), parents=None)
    git(world.clone, "checkout", "-q", "v1")


def test_a_detached_head_names_the_tag(world):
    old_rows_on_a_tag(world)

    findings = world.check(offline=True)

    assert findings["DETACHED"].message == "tag 'v1' is checked out, not a branch"
    assert findings["NOT IN HEAD"].message == (
        "1 stored commit not in tag 'v1', which is checked out")


def test_a_detached_head_without_a_tag_names_the_commit(world):
    git(world.clone, "checkout", "-q", "--detach")
    short = git(world.clone, "rev-parse", "--short", "HEAD")

    assert world.check(offline=True)["DETACHED"].message == (
        f"commit {short} is checked out, not a branch")


def test_offline_offers_the_default_the_clone_last_knew(world):
    git(world.clone, "checkout", "-q", "--detach")

    fixes = world.check(offline=True)["DETACHED"].fixes

    assert len(fixes) == 1 and fixes[0].endswith(" switch master")


def test_offline_with_no_recorded_default_offers_no_switch(world):
    git(world.clone, "remote", "set-head", "origin", "--delete")
    git(world.clone, "checkout", "-q", "--detach")

    assert world.check(offline=True)["DETACHED"].fixes == ()


def test_offline_offers_the_default_to_a_branch_that_tracks_nothing(world):
    git(world.clone, "switch", "-q", "-c", "mine")

    assert world.check(offline=True)["NO UPSTREAM"].fixes[0].endswith(" switch master")


def test_no_resync_commands_while_a_tag_is_checked_out(world):
    old_rows_on_a_tag(world)
    commit(world.clone, "older", "2025-06-01T00:00:00Z")

    findings = world.check(offline=True)

    for code in ("LOST", "OLD DATA"):
        assert findings[code].fixes == ()
        assert "fix the checkout before re-syncing" in findings[code].message


def test_no_resync_commands_on_the_wrong_branch(world):
    world.db.execute("UPDATE commits SET parents = NULL")
    world.rename_default("integration", keep_old=True)

    assert world.check()["OLD DATA"].fixes == ()


def test_resync_commands_are_given_on_a_good_checkout(world):
    world.db.execute("UPDATE commits SET parents = NULL")

    finding = world.check()["OLD DATA"]

    assert len(finding.fixes) == 2
    assert "checkout" not in finding.message


def test_a_shallow_detached_clone_is_only_told_to_unshallow(world, tmp_path):
    world.push("two", "2026-02-01T00:00:00Z")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", world.bare.as_uri(), str(shallow)],
                   check=True, capture_output=True)
    git(shallow, "checkout", "-q", "--detach")
    world.clone = shallow

    fixes = world.check(offline=True)["SHALLOW"].fixes

    assert len(fixes) == 1 and fixes[0].endswith(" fetch --unshallow")


# --- the command ---------------------------------------------------------------

@pytest.fixture
def cli_world(world, monkeypatch):
    """`kgit integrity` over `world`, with the repo list and DB stood in for."""
    import kgit

    rows = [{"_repo_id": REPO_ID, "file_path": str(world.clone)}]
    monkeypatch.setattr(kgit, "_resolve_pull_repos", lambda *a, **k: rows)
    monkeypatch.setattr(kgit.kospex, "kospex_db", world.db)
    monkeypatch.setattr(kgit.kospex, "get_latest_commit_datetime", lambda rid: world.since)
    monkeypatch.setattr(kgit, "warn_if_behind", lambda db: None)

    def run(*args):
        return CliRunner().invoke(kgit.cli, ["integrity", *args])

    return world, run


def test_command_exits_zero_when_everything_is_ok(cli_world):
    _, run = cli_world

    result = run("--all")

    assert result.exit_code == 0, result.output
    assert "Checked 1 repo: 1 ok" in result.output


def test_command_exits_zero_when_only_a_pull_is_needed(cli_world):
    world, run = cli_world
    world.push("two", "2026-02-01T00:00:00Z")

    result = run("--all")

    assert result.exit_code == 0, result.output
    assert "BEHIND" in result.output
    assert "1 needs only a pull or sync" in result.output


def test_command_exits_one_and_totals_lost_commits(cli_world):
    world, run = cli_world
    commit(world.clone, "older", "2025-06-01T00:00:00Z")
    world.since = "2026-01-01T00:00:00Z"

    result = run("--all", "--offline")

    assert result.exit_code == 1, result.output
    assert REPO_ID in result.output
    assert "Lost commits: 1 in 1 repo" in result.output
    assert "Remote not checked" in result.output


def test_command_strips_control_characters(cli_world, monkeypatch):
    world, run = cli_world
    monkeypatch.setattr(
        integrity, "check_repo",
        lambda *a, **k: [integrity.Finding("NOT CHECKED", "bad \x1b[31mremote", ())],
    )

    result = run("--all")

    assert "\x1b" not in result.output


def test_command_needs_exactly_one_scope():
    import kgit

    result = CliRunner().invoke(kgit.cli, ["integrity"])

    assert result.exit_code == 2
    assert "scope" in result.output


def test_command_points_to_the_docs_when_it_finds_something(cli_world):
    world, run = cli_world
    link = "https://docs.kospex.io/kgit#what-to-do-about-each-finding"

    assert link not in run("--all").output

    world.push("two", "2026-02-01T00:00:00Z")

    assert link in run("--all").output
