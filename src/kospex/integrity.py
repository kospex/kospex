"""`kgit integrity`: does a clone follow its remote, and does the DB match the clone.

Both links are checked because either one alone can look healthy: a clone on the
wrong branch can match the database exactly.

Read-only. It never writes to the database, and the only git command that reaches
the network is `ls-remote`, which changes nothing in the clone.
"""

import os
import shlex
import subprocess
import sys
from dataclasses import dataclass

import kospex_utils as KospexUtils
from kospex_git import KospexGit

# Findings a `kgit pull` (or the sync it runs) sorts out by itself.
PULL_FIXES = ("BEHIND", "NOT SYNCED")

REMOTE_TIMEOUT_SECONDS = 60

# While one of these stands, a re-sync would read the wrong history
CHECKOUT_FINDINGS = ("DETACHED", "NO UPSTREAM", "GONE", "BRANCH", "REWRITTEN", "LOCAL")
HELD_BACK = "; fix the checkout before re-syncing"

# How far back through a remote-tracking ref's reflog to look for dropped commits
REFLOG_ENTRIES = 50


@dataclass(frozen=True)
class Finding:
    code: str
    message: str
    fixes: tuple = ()
    lost: int = 0  # commits a normal sync will skip (LOST only)

    @property
    def needs_attention(self):
        """True when a plain pull and sync won't put this right."""
        return self.code not in PULL_FIXES


def _plural(count, noun="commit"):
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _git(path, *args, env=None, config=(), timeout=None):
    """Run git in `path`. Returns (ok, stdout or the error text)."""
    argv = ["git", "-C", str(path), *config, *args]
    try:
        proc = subprocess.run(
            argv, capture_output=True, env={**os.environ, **(env or {})},
            timeout=timeout, check=False, **KospexUtils.SUBPROCESS_TEXT,
        )
    except subprocess.TimeoutExpired:
        return False, f"no answer after {timeout} seconds"
    except OSError as exc:
        return False, str(exc)
    if proc.returncode != 0:
        return False, proc.stderr.strip()
    return True, proc.stdout.strip()


def _output(path, *args):
    """git's stdout, or None if the command failed."""
    ok, out = _git(path, *args)
    return out if ok else None


def _command(path, *args):
    """A git command for the user to run, quoted: paths and branch names are data."""
    return shlex.join(["git", "-C", str(path), *args])


def _ask_remote(path, remote, branch, no_prompt):
    """(default branch, tracked branch's hash, error) as the remote reports them.

    The default is None when the remote's HEAD names no branch, and the hash is
    None when the remote has no branch of that name.
    """
    config, env = [], {}
    if no_prompt:
        config = ["-c", "credential.interactive=false"]
        env = {"GIT_TERMINAL_PROMPT": "0"}
    refs = ["HEAD"] + ([f"refs/heads/{branch}"] if branch else [])
    ok, out = _git(path, "ls-remote", "--symref", "--", remote, *refs,
                   env=env, config=config, timeout=REMOTE_TIMEOUT_SECONDS)
    if not ok:
        lines = [line.strip() for line in out.splitlines() if line.strip()]
        fatal = [line for line in lines if line.startswith(("fatal:", "ERROR:"))]
        return None, None, (fatal or lines or ["git ls-remote failed"])[0]

    default = tracked = None
    for line in out.splitlines():
        value, _, name = line.partition("\t")
        if name == "HEAD" and value.startswith("ref: refs/heads/"):
            default = value[len("ref: refs/heads/"):]
        elif branch and name == f"refs/heads/{branch}":
            tracked = value
    return default, tracked, None


def _safe_name(path, name):
    """True if a branch or remote name can go in a command as a plain argument.

    Names come from the remote and the clone's config. Quoting stops the shell
    reading them, but not git reading a leading "-" as an option.
    """
    return not name.startswith("-") and _git(path, "check-ref-format", "--branch", name)[0]


def _recorded_default(path):
    """The default branch as the clone last knew it (origin/HEAD), or None."""
    ref = _output(path, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    return ref.removeprefix("refs/remotes/origin/") if ref else None


def _checked_out(path):
    """What a detached HEAD is on, in words: its tag, else its commit."""
    tags = _output(path, "tag", "--points-at", "HEAD", "--sort=-version:refname")
    if tags:
        return f"tag '{tags.splitlines()[0]}'"
    return f"commit {_output(path, 'rev-parse', '--short', 'HEAD')}"


def _switch_to(path, branch):
    """The command to switch to `branch`, or nothing if there's no safe one."""
    if not branch or not _safe_name(path, branch):
        return ()
    return (_command(path, "switch", branch),)


def _switch_fixes(path, repo_id, remote, default):
    if not (_safe_name(path, remote) and _safe_name(path, default)):
        return ()
    return (
        _command(path, "fetch", "--prune", remote),
        _command(path, "remote", "set-head", remote, "--auto"),
        _command(path, "switch", default),
        shlex.join(["kgit", "pull", repo_id]),
        # The new branch can hold commits older than the newest stored one.
        shlex.join(["kgit", "integrity", repo_id]),
    )


def _resync_fixes(path):
    """Re-read the clone's whole history: there is no command line option for it."""
    code = ("import sys; from kospex_core import Kospex; "
            'Kospex().sync_repo(sys.argv[1], from_date="1970-01-01T00:00:00Z")')
    return (
        shlex.join([sys.executable, "-c", code, str(path)]),
        shlex.join(["kospex", "sync-metadata", "-force", "-repo", str(path)]),
    )


def _remote_findings(db, path, repo_id, offline, no_prompt):
    """What the clone's branch looks like, here and on its remote."""
    findings = []
    pull = shlex.join(["kgit", "pull", repo_id])
    branch = _output(path, "symbolic-ref", "-q", "--short", "HEAD")
    remote = merge = None
    if branch:
        remote = _output(path, "config", f"branch.{branch}.remote")
        merge = _output(path, "config", f"branch.{branch}.merge")
    # A remote of "." tracks a local branch, and a merge ref that isn't a branch
    # (a tag, say) can't be looked up as one: neither is a branch to follow
    tracked = None
    if remote and remote != "." and merge and merge.startswith("refs/heads/"):
        tracked = merge.removeprefix("refs/heads/")

    default = remote_hash = error = None
    if not offline:
        asked = remote if tracked else "origin"
        default, remote_hash, error = _ask_remote(path, asked, tracked, no_prompt)

    # Offline, the switch is suggested from what the clone last knew
    known = _recorded_default(path) if offline else default
    if not branch:
        message = f"{_checked_out(path)} is checked out, not a branch"
        fixes = _switch_to(path, known)
        loose = _output(path, "rev-list", "--count", "HEAD", "--not",
                        "--branches", "--remotes", "--tags")
        if loose and loose != "0":
            # Switching away would leave these with no name to find them by
            message += f", and HEAD has {_plural(int(loose))} on no branch"
            short = _output(path, "rev-parse", "--short", "HEAD")
            fixes = (_command(path, "branch", f"kept-{short}", "HEAD"),) + fixes
        findings.append(Finding("DETACHED", message, fixes))
    elif not tracked:
        findings.append(Finding(
            "NO UPSTREAM", f"branch '{branch}' tracks no branch on a remote, so it can't be pulled",
            _switch_to(path, known) if known != branch else (),
        ))

    if error:
        findings.append(Finding("NOT CHECKED", f"couldn't read the remote: {error}"))
    elif not offline and tracked:
        if default and not _safe_name(path, default):
            unsafe = f" ('{default}' is not a safe branch name, so no commands are given)"
        else:
            unsafe = ""
        if remote_hash is None:
            if default:
                findings.append(Finding(
                    "GONE",
                    f"tracked branch '{tracked}' was deleted on the remote; "
                    f"default is '{default}'{unsafe}",
                    _switch_fixes(path, repo_id, remote, default),
                ))
            else:
                findings.append(Finding(
                    "GONE",
                    f"tracked branch '{tracked}' was deleted on the remote, "
                    "which names no default branch",
                ))
        elif not default:
            findings.append(Finding(
                "NOT CHECKED",
                f"the remote names no default branch, so '{tracked}' can't be compared with it",
            ))
        elif tracked != default:
            findings.append(Finding(
                "BRANCH", f"on '{tracked}'; default is '{default}'{unsafe}",
                _switch_fixes(path, repo_id, remote, default),
            ))

    own, dropped = _unpushed(path) if tracked else (set(), set())
    # No reset is suggested for either: it would throw commits away
    look = (_command(path, "log", "--oneline", "@{upstream}..HEAD"),)
    if dropped:
        stored = len(dropped & _stored_hashes(db, repo_id))
        findings.append(Finding(
            "REWRITTEN",
            f"the remote's history was rewritten: it dropped {_plural(len(dropped))} that "
            f"the clone still has, {stored} of them stored in kospex",
            look,
        ))
    if own:
        findings.append(Finding("LOCAL", f"{_plural(len(own))} not on the tracked branch", look))
    if remote_hash and remote_hash != _output(path, "rev-parse", "HEAD"):
        have_it, _ = _git(path, "merge-base", "--is-ancestor", remote_hash, "HEAD")
        if not have_it:
            message = f"the remote's '{tracked}' has commits the clone doesn't"
            if own or dropped:
                findings.append(Finding(
                    "BEHIND",
                    f"{message}, and the clone has commits it doesn't: "
                    "a fast-forward pull will fail",
                ))
            else:
                findings.append(Finding("BEHIND", message, (pull,)))
    return findings


def _resync_finding(code, message, path, hold, lost=0):
    """A finding a full re-sync repairs, without the commands while `hold` is set."""
    if hold:
        return Finding(code, message + HELD_BACK, lost=lost)
    return Finding(code, message, _resync_fixes(path), lost=lost)


def _database_findings(db, path, repo_id, since, detached=None, hold=False):
    """Compare the clone's HEAD with the commits stored for the repo.

    since: the newest stored commit time, which is where an incremental sync
    starts, or None if nothing is stored.
    detached: what a detached HEAD is on, or None when a branch is checked out.
    hold: the checkout is wrong, so give no re-sync commands.
    """
    stored = _stored_hashes(db, repo_id)
    out = _output(path, "rev-list", "HEAD")
    if out is None:
        # A repository with no commits yet has nothing to compare
        if not stored and _output(path, "rev-parse", "--git-dir") is not None:
            return []
        return [Finding("NOT CHECKED", "git couldn't read the history at HEAD",
                        (_command(path, "log", "-1"),))]

    in_git = set(out.split())
    missing = in_git - stored
    findings = []
    if missing:
        # The same window an incremental sync gives git log
        window = [f"--since={since}"] if since else []
        fetched = _output(path, "rev-list", *window, "HEAD")
        lost = missing - set((fetched or "").split())
        if lost:
            findings.append(_resync_finding(
                "LOST",
                f"git {len(in_git)}, synced {len(in_git) - len(missing)}: "
                f"{_plural(len(lost))} a normal sync will skip",
                path, hold, lost=len(lost),
            ))
        if missing - lost:
            waiting = len(missing - lost)
            findings.append(Finding(
                "NOT SYNCED",
                f"{_plural(waiting)} in the clone {'isn' if waiting == 1 else 'aren'}'t in "
                f"the database yet; the next sync will add {'it' if waiting == 1 else 'them'}",
                (shlex.join(["kgit", "pull", repo_id]),),
            ))

    gone = stored - in_git
    if gone:
        stored_commits = _plural(len(gone), "stored commit")
        if detached:
            message = f"{stored_commits} not in {detached}, which is checked out"
        else:
            message = (f"{stored_commits} no longer in the checked-out branch "
                       "(history rewritten, or another branch was synced)")
        findings.append(Finding("NOT IN HEAD", message))

    (old,) = db.execute(
        "SELECT COUNT(*) FROM commits WHERE _repo_id = ? AND parents IS NULL", (repo_id,)
    ).fetchone()
    if old:
        findings.append(_resync_finding(
            "OLD DATA", f"{_plural(old)} stored by a kospex older than 0.1.0", path, hold,
        ))
    return findings


def _stored_hashes(db, repo_id):
    cursor = db.execute("SELECT hash FROM commits WHERE _repo_id = ?", (repo_id,))
    return {row[0] for row in cursor.fetchall()}


def _unpushed(path):
    """(own, dropped): the commits in HEAD that aren't on the tracked branch.

    `dropped` were on it at an earlier fetch, so the remote's history was
    rewritten to remove them. `own` have never been seen there. The earlier
    values come from the remote-tracking ref's reflog.
    """
    out = _output(path, "rev-list", "HEAD", "--not", "@{upstream}")
    ahead = set((out or "").split())
    ref = _output(path, "rev-parse", "--symbolic-full-name", "@{upstream}")
    if not ahead or not ref:
        return ahead, set()
    entries = _output(path, "reflog", "show", "--format=%H", ref) or ""
    earlier = []
    for i in range(1, min(len(entries.split()), REFLOG_ENTRIES) + 1):
        # A value git has since pruned can't be asked about
        if value := _output(path, "rev-parse", "-q", "--verify", f"{ref}@{{{i}}}"):
            earlier.append(value)
    if not earlier:
        return ahead, set()
    out = _output(path, "rev-list", "HEAD", "--not", "@{upstream}", *earlier)
    own = set((out or "").split())
    return own, ahead - own


def _sync_repo_id(path):
    """The repo_id a sync of this clone would store under, or None if unreadable."""
    try:
        clone = KospexGit()
        clone.set_repo(path)
        return clone.get_repo_id()
    except Exception:  # sync would fail on it too; the database check still runs
        return None


def check_repo(db, repo, since, offline=False, no_prompt=False):
    """The findings for one `repos` row. An empty list means nothing is wrong.

    Args:
        db: the kospex database, or any connection with a `commits` table.
        repo: a mapping with `_repo_id` and `file_path`.
        since: the newest stored commit time for the repo, or None.
        offline: don't ask the remote. Branch problems there can't be seen.
        no_prompt: fail instead of asking for credentials.
    """
    repo_id, path = repo["_repo_id"], repo.get("file_path")
    if not path or not os.path.exists(os.path.join(path, ".git")):
        return [Finding("NO CLONE", f"no git clone at {path or '(no path recorded)'}")]

    findings = _remote_findings(db, path, repo_id, offline, no_prompt)
    hold = any(f.code in CHECKOUT_FINDINGS for f in findings)
    if _output(path, "rev-parse", "--is-shallow-repository") == "true":
        unshallow = (_command(path, "fetch", "--unshallow"),)
        findings.insert(0, Finding(
            "SHALLOW", "the clone's history is cut off" + (HELD_BACK if hold else ""),
            unshallow if hold else unshallow + _resync_fixes(path),
        ))
    now = _sync_repo_id(path)
    if now and now != repo_id:
        # Sync stores this clone under the new id, so comparing the old row's
        # commits would report "not synced" for ever
        findings.append(Finding(
            "MOVED",
            f"the clone's origin now gives repo id '{now}', which is where a sync stores it; "
            "commits not compared",
        ))
    else:
        on_branch = _output(path, "symbolic-ref", "-q", "HEAD")
        detached = None if on_branch else _checked_out(path)
        findings += _database_findings(db, path, repo_id, since, detached, hold)
    return findings
