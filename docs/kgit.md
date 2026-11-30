# kgit

The kgit command is a helper for some git commands and utilities on repos.

## clone

The clone function is a wrapper around the CLI git installed on your machine.
It will authenticate with your credentials as it's running in your shell.

```bash
kgit clone https://github.com/OWNER/REPO
```

By default, the clone command clones the repo to the `KOSPEX_CODE/SERVER/ORG/REPO`
file structure and syncs the entire git history to the kospex database.

You can confirm the sync by running the following kospex command:

```bash
kospex list-repos -db
```

### Cloning a list of repos in a file

To clone and sync in bulk you can use the `-filename FILENAME` switch:

```bash
kgit clone -filename FILENAME
```

For example, the contents of the file might look like:

```
https://github.com/kospex/kospex
# This is a comment
https://github.com/mergestat/mergestat-lite
```

Blank lines and lines starting with `#` are skipped. A repository already in
`KOSPEX_CODE` is pulled instead of cloned. One that fails doesn't stop the rest:
kgit lists the failed and refused repositories at the end, and exits 1 if any
failed.

## sync

`kgit sync --org` clones (or pulls) and syncs every repository in a GitHub
organisation. `kgit sync --user` does the same for the repositories a user owns.

Like every kospex pull, the pull of an existing clone is fast-forward only, whatever
your `pull.rebase` / `pull.ff` settings say. A clone that can't be fast-forwarded,
because the remote's history was rewritten or the clone has commits of its own, is
left as it was and recorded as `failed` ("clone or pull failed"), not synced.

```bash
kgit sync --org acme
kgit sync --user octocat
```

The owner can be given as `acme`, `github.com/acme`, `https://github.com/acme`
or `github.com~acme`. Giving an organisation to `--user`, or a user to `--org`,
is an error that tells you which flag to use. GitHub only, for now.

It needs a GitHub token, from the same variables as [`kgit github`](#github), and
prints which variable it used. `-no-auth` lists public repositories without one,
within GitHub's 60 requests an hour.

### Resuming, and syncing a few at a time

The listing is saved in the kospex database as a **run**, with a status for each
repository: `pending`, `in_progress`, `synced`, `skipped`, `failed` or `gone`. If a sync is
interrupted, or one repository fails, run the same command again and it carries on
from the saved run rather than listing and syncing everything again.

```bash
kgit sync --org acme -inventory   # list and save the repos; clone nothing
kgit sync --org acme -next 10     # sync the next 10, then stop
kgit sync --org acme -status      # progress so far, from the database only
```

- **`-inventory`** saves the listing and prints what the organisation has, compared
  with what kospex already holds: active, archived, forks, already in kospex,
  changed since kospex last fetched, and in kospex but no longer listed. It needs
  only the token, not git credentials. If a run is already partway through, it
  prints the comparison but keeps that run: add `-refresh` to merge the new
  listing into it, or `-restart` to replace it.
- **`-next N`** syncs the next N repositories, most recently pushed first, so a
  large organisation can be synced from a schedule. A 1,000-repo organisation at
  `-next 10` takes 100 runs. Once every repository is done, the next run lists the
  organisation again.
- **`-status`** shows the latest run: counts, the failures with their reasons, and
  repositories kospex has that the listing didn't include. No network.
- **`-refresh`** lists the organisation again and merges it into the unfinished
  run, keeping each repository's progress. New repositories are added as
  `pending`; ones no longer listed become `gone` (deleted, renamed, transferred,
  or no longer visible to the token), with what they were in the detail; and
  everything else gets its new pushed date and flags. A repository archived since
  keeps its status. Without `-refresh`, resuming a run never lists again.
- **`-restart`** closes the unfinished run and starts from a fresh listing, with
  every repository pending again.
- **`-retry-failed`** retries repositories that failed earlier in the unfinished
  run. Without it, a failure is retried on the next listing.

A run's times are in `org_sync_runs`:

- `started_at`: when the run was created (its first listing), not when syncing began.
- `listed_at`: when the run was last listed. `-refresh` updates it, and so does
  `-active` when it lists again.
- `finished_at`: when every repository was done, or the run was replaced by
  `-restart`. It's empty while the run is unfinished.

Each repository in `org_sync_items` has its own `started_at` and `finished_at`
for its clone and sync.

Only one sync of an organisation runs at a time. A second one finds the lock,
says so, and exits 0, so overlapping scheduled runs are harmless. A sync is
never interrupted for taking a long time. If a sync crashes, the next one
notices its process has gone and takes over the lock. The lock file is
`org-sync-<org>.lock` in `~/kospex`.

### Only active repositories: `-active`

A large organisation is mostly dormant. `-active` syncs only the repositories
pushed to in the last 90 days, or `-active N` for the last N days:

```bash
kgit sync --org acme -inventory              # list and save every repo
kgit sync --org acme -status -active 365     # how many were pushed to in a year
kgit sync --org acme -active 365             # sync those
kgit sync --org acme -active 365 -next 50    # or 50 at a time, from a schedule
```

- **Put the organisation before `-active`.** The number is optional, so in
  `kgit sync --org -active acme` the `acme` is read as the number of days.
- **The rest stay `pending`**, not skipped, so a later run with a wider window,
  or without `-active`, syncs them. The run stays unfinished until then.
- **Inside the window, a repository is cloned if it's new to kospex and pulled
  if it isn't.** Outside it, the run leaves repositories alone, including ones
  cloned earlier: keep those up to date with `kgit pull --org acme`.
- **The window counts back from now**, using the pushed dates from the listing.
  If the run's listing is more than 2 days old, `-active` lists the organisation
  again and merges it in, as `-refresh` does, so a scheduled run picks up new
  repositories and ones that have come back to life. Set
  `KOSPEX_ORG_SYNC_REFRESH_DAYS` to change the 2 days; `0` lists every time.
- **The pushed date counts a push to any branch or tag**, not only commits to
  the default branch. Bots that push branches, such as Dependabot and Renovate,
  make some dormant repositories look active. No active repository is left out.

### What changed between listings: `-history`

Every saved listing is recorded: the first one of each run, and each refresh,
including the ones `-active` makes by itself. A weekly scheduled run therefore
builds a history of the organisation. `-history` shows it, from the database
only:

```bash
kgit sync --org acme -history
```

Each row counts the changes since the listing before: repositories that are
`new` (in no earlier listing), `gone`, `back` (listed before, missing from the
previous listing), `renamed`, newly archived (`archived+`) and `unarchived`, with
the totals for archived, forks, private and internal repositories. The counts
are kept in `org_sync_listings`. A listing saved before kospex recorded
internal repositories has an empty `internal`.

To see which repositories changed, use three columns of `org_sync_items`.
They're recorded for every repository in the listing, synced or not:

- `first_listed_at`: the first listing of the organisation that had it. It
  carries across runs, and across a rename.
- `archived_seen_at`: the first listing that found it archived after one that
  didn't. It's empty if it isn't archived, or if it was already archived when
  first listed, because kospex can't know when that happened. It's as precise
  as your listings: weekly listings date an archive to within a week.
- `created_at`: when GitHub says the repository was created. A repository
  first listed recently but created long ago was transferred in, or has only
  just become visible to the token.

For example, run against `~/kospex/kospex.db` with `sqlite3`, the repositories
added in the last 30 days:

```sql
SELECT _repo_id, clone_url, provider_repo_id, created_at, first_listed_at
  FROM org_sync_items
 WHERE run_id = (SELECT MAX(run_id) FROM org_sync_runs WHERE org_key = 'github.com~acme')
   AND status != 'gone'
   AND first_listed_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-30 days')
   AND first_listed_at > (SELECT MIN(listed_at) FROM org_sync_listings
                           WHERE org_key = 'github.com~acme')
 ORDER BY first_listed_at;
```

The last condition leaves out the organisation's first listing, where every
repository is new.

For the repositories archived in the last 30 days, use `archived_seen_at` in
place of `first_listed_at` in the first condition, and drop the last one. For
the repositories that have disappeared since the run began, use
`status = 'gone'`. Those rows' `finished_at` says when a refresh first found
them missing, and `detail` says what they were before, such as `was synced`. A
renamed repository's old name is one of them, with its new name in the detail:
`was synced, renamed to github.com~acme~new`.

A repository missing from the listing after a `-restart` has no row in the
new run. `-history` still counts it as gone.

### Public, private and internal repositories

Each listed repository's visibility is recorded as GitHub reports it, in
`org_sync_items.visibility`:

- `public`: anyone can read it.
- `private`: only the people and teams given access to it.
- `internal`: every member of the enterprise can read it, across all of its
  organisations, but not the public. Only organisations owned by a GitHub
  Enterprise account (Cloud or Server) have internal repositories.

`-inventory` and `-status` count each one:

```
  public       120     private       14     internal 1,178
```

`private` (`1` or `0`) still means GitHub said `private`, so an internal
repository has `private = 0`. Repositories listed before kospex recorded
visibility have an empty `visibility`, counted as `not recorded`. To fill it
in for an unfinished run, list the organisation again into the run. This
clones nothing:

```bash
kgit sync --org acme -inventory -refresh
```

A finished run can't be listed again: the next listing of the organisation
starts a new run and records it.

### What each command records

A run is often worked through over several commands with different options:
`-inventory`, then `-next 10` a few times, then `-active 90`. Each
`kgit sync --org` / `--user` command that lists or syncs gets a row in
`org_sync_commands`:

- the command and its options, as typed, ready to copy;
- the listing it saved (`first`, `refresh` or `restart`) and what it changed;
- how many repositories it synced, skipped and failed;
- the GitHub token it used: the login it belongs to, its kind (`fine-grained`,
  `classic`, `app` or `oauth`, from its prefix), the environment variable it
  came from, and its expiry as GitHub reports it. `-no-auth` is recorded as
  `none`. **The token itself is never stored.**

`finished_at` is empty for a command that is still running or was stopped,
for example with Ctrl-C, and `error` says why a command stopped early. Reads
(`-status`, `-history`) aren't recorded, and nor is a command refused before it
did anything: a rejected token, an owner that doesn't exist, or a run already
in progress.

The token matters because a fine-grained token limited to some of an
organisation's repositories lists fewer of them: after a `-refresh` with a
different token, the repositories it can't see are `gone`. To see which token
listed each time:

```sql
SELECT started_at, command, listing, [new], gone, auth_login, auth_kind,
       auth_source, auth_expires_at
  FROM org_sync_commands
 WHERE org_key = 'github.com~acme'
 ORDER BY started_at;
```

Suggestions kgit prints, such as `Continue with: ...` and `Resume with: ...`,
repeat every option the command was given (`-active`, `-next`, `-ssh`,
`-no-prompt`, `-skip-archived`, the fork options and `-no-auth`), so a copied
suggestion does what was asked. `-retry-failed`, `-inventory`, `-refresh` and
`-restart` aren't carried over.

### Forks, archived repositories and other options

- **Forks are skipped, but recorded** with their parent and the root of their fork
  network. `-include-forks` syncs them. To sync forks by default, for example
  when kospex is installed for a company's own repositories, set
  `KOSPEX_CLONE_FORKS_DEFAULT=true` in the environment or `~/kospex/kospex.env`.
  `-skip-forks` overrides that for one run.
- **Archived repositories are synced** unless `-skip-archived`.
- **`--user`** leaves out repositories owned by other accounts. GitHub lists the
  ones a user collaborates on or is a member of alongside their own.
- **`-ssh`** clones with SSH URLs instead of HTTPS.
- **`-no-prompt`** makes git fail instead of asking for credentials, for
  unattended runs. The failure is recorded and the run moves on.

For example, from cron, with a token set in cron's environment:

```
*/30 * * * * kgit sync --org acme -next 10 -no-prompt
```

## bitbucket

All bitbucket commands require Atlassian credentials in the environment. The following
variables are required:

- `BITBUCKET_API_TOKEN` — an Atlassian API token
- `BITBUCKET_EMAIL` — your Atlassian account email (or `BITBUCKET_USERNAME`, but not both)

See [Troubleshooting → Bitbucket authentication](troubleshooting#bitbucket-authentication)
for the token types, required scopes and worked examples.

> *Historical:* the old `BITBUCKET_USERNAME` + `BITBUCKET_APP_PASSWORD` method stopped
> working on 2026-06-09, when Atlassian permanently disabled all app passwords. Use an
> API token as above.

```bash
kgit bitbucket -test-auth
```

This flag will check if the credentials work, display the status and exit.

```bash
kgit bitbucket -workspace WORKSPACE
```

If you want to write all the clone URLs to a file you can use the `-out-repo-list FILENAME` switch:

```bash
kgit bitbucket -workspace WORKSPACE -out-repo-list FILENAME
```

This can be used with the `kgit clone -filename` switch as shown above.

## github

The github function can interact with both authenticated and public orgs and users.

For authenticated requests, set a GitHub Personal Access Token (PAT) in one of
these environment variables. kgit checks them in this order and uses the first
one that is set and not empty:

1. `GITHUB_AUTH_TOKEN`: kospex's own name, so a token set for kospex wins
2. `GH_TOKEN`: the gh CLI's name
3. `GITHUB_TOKEN`: also read by the gh CLI, and what GitHub Actions provides

Surrounding whitespace is ignored. For read-only use, a token with no scopes
(classic) or "Public repositories (read-only)" (fine-grained) is enough.

```bash
kgit github -test-auth
```

This `-test-auth` flag checks the token works, prints which variable it came
from (never the token itself), and exits.

To list an owner's repos, give the organisation or user name:

```bash
kgit github acme                     # an organisation's repos
kgit github octocat                  # the repos a user owns
kgit github octocat -include-member  # also the ones they don't own
```

For a user, kgit lists only the repos the user owns by default, forks included,
as `kgit sync --user` does. GitHub's listing for a user also returns repos they
collaborate on or reach through an organisation: for `octocat`, 8 owned and 203
in all. `-include-member` lists those too. For your own account, that includes
your organisations' repos. An organisation's listing is always its own repos.

`-out-repo-list FILENAME` writes the clone URLs of the listed repos to a file,
for `kgit clone -filename`; add `-ssh-clone-url` for SSH URLs.

`-sync` clones and syncs the owner's repos. It runs
[`kgit sync --org` or `--user`](#sync), whichever the owner is, so it saves the
listing as a run, resumes after an interruption, and skips forks unless told
otherwise:

```bash
kgit github acme -sync      # the same as: kgit sync --org acme
```

For that command's other options (`-next`, `-include-forks`, `-ssh` and so on),
use `kgit sync` directly. `-sync` can't be combined with `-include-member`,
`-out-repo-list` or `-ssh-clone-url`, which only apply to the listing.

## gitlab

> **Experimental.** `kgit gitlab` is new, and its options and output may change.
> It has been tried against gitlab.com, not yet against a self-managed GitLab.

`kgit gitlab` lists GitLab groups and projects, on gitlab.com or your own server,
and writes a list of clone URLs for [`kgit clone -filename`](#cloning-a-list-of-repos-in-a-file).
It only reads from GitLab, and saves nothing to the kospex database. `kgit sync URL`
works for one GitLab repository, but `kgit sync --org` doesn't support GitLab groups
yet.

### Setting up

Set these in the environment or `~/kospex/kospex.env`:

- `GITLAB_TOKEN`: a personal access token with the `read_api` scope
- `GITLAB_URL`: your server, such as `https://gitlab.example.com`. Without it,
  kgit uses `https://gitlab.com`

`--server` overrides `GITLAB_URL` for one command, as a host, `host:port` or
https URL. Only https is accepted, and redirects aren't followed, so give the
server's own address. kgit prints the server before sending the token to it.

```bash
kgit gitlab -test-auth
kgit gitlab -test-auth --server gitlab.example.com:8929
```

`-test-auth` shows the token's user, and its scopes, expiry and the GitLab version
where the server reports them. It never prints the token.

If your server's certificate comes from an internal certificate authority, set
`REQUESTS_CA_BUNDLE` to its CA bundle for `kgit gitlab`, and `GIT_SSL_CAINFO` for
git itself when cloning over HTTPS.

### Groups

```bash
kgit gitlab --groups                  # the groups you're a member of
kgit gitlab --groups --group acme     # every level of subgroups under acme
kgit gitlab --groups --tree           # indented under their parents
```

The table shows each group's `parent_id`, the `id` of the group above it. It is
blank for a top-level group.

`--tree` indents each group under its parent and shows its own name instead of
`full_path`, so use the default table to copy a path for `--group`. A group whose
parent isn't in the listing starts at the left with its full path.

An administrator's token lists every group on the server.

### Projects

```bash
kgit gitlab --group acme                      # includes all subgroups
kgit gitlab --group acme/platform -active     # activity in the last 90 days
kgit gitlab --group acme -active 365
```

`--group` takes a group's full path, its numeric id or its URL. `--org` is the
same option. Projects only shared into the group are not listed.

`-active` uses GitLab's *last activity* date, which counts more than pushes, such
as issues and merge requests. GitLab has no last-push date in its project listing,
so this is not the same as `kgit sync --org ... -active` on GitHub.

### Cloning a group

```bash
kgit gitlab --group acme -active -out-repo-list repos.txt
kgit clone -filename repos.txt
```

`-out-repo-list` writes HTTPS clone URLs, or SSH URLs with `-ssh-clone-url`.

- **Forks are left out** unless `-include-forks`.
- **Empty projects are left out.**
- **Archived projects are included** unless `-skip-archived`.
- The table's `left out` column says why a project isn't in the list.

Cloning uses **git's own credentials, not `GITLAB_TOKEN`**. Over HTTPS, give git a
token with `read_repository`: your account password usually won't work, though a
browser sign-in through Git Credential Manager may. With `-ssh-clone-url`, git
uses your SSH key. Try a few repositories before a large list.

Subgroups become nested directories, `KOSPEX_CODE/SERVER/GROUP/SUBGROUP/REPO`,
and their repo ids use `~~` between groups:
`gitlab.example.com~acme~~platform~app`. A port in the server address is not part
of the repo id.

### Saving the raw data

`-out-raw FILE` writes everything GitLab returned for the listing as JSON, with
secret fields such as runner registration tokens removed. It includes every
project, whatever `-active` shows. The file can describe private projects, so
treat it as you would the code.

```bash
kgit gitlab --groups -out-raw groups.json
kgit gitlab --group acme -out-raw projects.json
```

### Limitations

- `kgit sync --org` doesn't support GitLab groups: use a clone list.
- To update clones later, use `kgit pull --server HOST` or `kgit pull --all`.
  `kgit pull --org` covers one group, not its subgroups.
- A GitLab installed under a path (`https://example.com/gitlab`) works for
  listing, but the path becomes part of the group in each repo id. kgit warns you.

## pull

`kgit pull` updates clones kospex already has, then syncs them. It never clones
anything new. It needs a scope:

```bash
kgit pull github.com~acme~app    # one repo, by repo id
kgit pull --org acme             # every repo of an org in kospex
kgit pull --server gitlab.com    # every repo on a git server
kgit pull --all                  # every repo
kgit pull --org acme --check     # how stale each clone is; no network
kgit pull --all --stale 30       # only repos not refreshed in 30 days
```

The pull is fast-forward only: a clone that can't be fast-forwarded is left as
it was, reported, and not synced.

### Only stale repos: `--stale DAYS`

`--stale DAYS` narrows any scope to the repos whose last refresh was more than
DAYS days ago. The last refresh is `last_fetch`, the time kgit last pulled or
cloned the repo. A repo that kgit never fetched (one synced before kospex
recorded fetches, or with `kospex sync-directory`) uses `last_sync` instead,
and a repo with neither always counts as stale.

```bash
kgit pull --check --all --stale 30   # which ones, offline
kgit pull --all --stale 30           # Pulling 14 of 403 repos not refreshed in 30 days.
```

With `--check`, the report shows only those repos. When none are stale, kgit
says so and exits successfully, so `--stale` is safe in a schedule. The
`fetch_age` column in `--check` uses the same rule: a repo's `last_fetch` says
`never` when it fell back to `last_sync`.

`--org` accepts the same forms as `kgit sync --org`: `acme`, `github.com/acme`,
`https://github.com/acme` or the org key `github.com~acme`. Unlike `kgit sync`,
which asks GitHub, `kgit pull` matches the value against the orgs already in
kospex, on any git server, ignoring case:

- **One match** is used, and kgit prints the org key it chose, for example
  `Using org github.com~acme`.
- **More than one match**, such as `acme` on both github.com and gitlab.com, is
  an error listing both keys. Give the key, or the host and owner
  (`gitlab.com/acme`).
- **A repository** (`github.com/acme/app`) is an error giving the repo id to
  use instead.
- **A git server** (`gitlab.com`, or a host whose repos have no owner, such as
  `go.googlesource.com`) is an error suggesting `--server`.
- **An org kospex doesn't have** is an error suggesting `kgit sync --org` first.

GitLab nested groups work as `gitlab.com/group/subgroup` or by their org key,
`gitlab.com~group~~subgroup`. A name without `--org` is always read as a repo id.

## integrity

`kgit pull --check` says which clones are due a pull. `kgit integrity` says
whether what kospex holds can be trusted: whether each clone still follows its
remote, and whether the database has the commits in the clone.

```bash
kgit integrity --all                      # every repo
kgit integrity --org acme                 # or --server HOST, or one repo id
kgit integrity --all --offline            # no network
kgit integrity --all --no-prompt          # unattended: fail instead of asking for a password
```

It takes the same scopes as `kgit pull`. It changes nothing: for each finding it
prints the commands to run, where there are some. See
[What to do about each finding](#what-to-do-about-each-finding).

| Finding | Meaning |
|---|---|
| `LOST` | commits in the clone that a normal sync will skip |
| `GONE` | the branch the clone tracks was deleted on the remote |
| `BRANCH` | the clone isn't on the remote's default branch |
| `DETACHED` | no branch is checked out |
| `NO UPSTREAM` | the branch tracks nothing on a remote |
| `REWRITTEN` | the remote's history was rewritten, and the clone still has the commits it dropped |
| `LOCAL` | the clone has commits that aren't on the tracked branch |
| `NOT IN HEAD` | the database has commits the branch no longer contains |
| `OLD DATA` | commits stored by a kospex older than 0.1.0 |
| `MOVED` | the clone's origin now gives another repo id; a sync stores it there |
| `SHALLOW` | the clone's history is cut off |
| `NO CLONE` | there is no clone at the recorded path |
| `NOT CHECKED` | the remote or the clone couldn't be read |
| `BEHIND` | the remote has commits the clone doesn't |
| `NOT SYNCED` | commits in the clone that aren't in the database yet; the next sync adds them |

**Exit status:** 1 if any repo has a finding that a pull won't put right, which
is every finding except `BEHIND` and `NOT SYNCED`. A `BEHIND` clone that also has
its own commits is reported as `LOCAL` or `REWRITTEN` too.

### What to do about each finding

The commands `kgit integrity` prints are a starting point, not the whole repair,
and some findings print none. This section covers each one.

`PATH` is the clone, `REPO_ID` the repo's id and `BRANCH` the remote's default
branch.

#### Fix them in this order

A repo can have several findings, and an early one can cause the later ones. Run
`kgit integrity REPO_ID` again after each step.

1. **The clone itself:** `NO CLONE`, `MOVED`, `SHALLOW`, `NOT CHECKED`
2. **What is checked out:** `DETACHED`, `NO UPSTREAM`, `GONE`, `BRANCH`,
   `REWRITTEN`, `LOCAL`
3. **Catch up:** `BEHIND`, `NOT SYNCED`
4. **Repair the database:** `LOST`, `OLD DATA`
5. **What is left over:** `NOT IN HEAD`

**Don't re-read history (step 4) while the wrong thing is checked out** (step 2):
a re-sync reads only what is checked out. While a step 2 finding stands, `kgit
integrity` says "fix the checkout before re-syncing" instead of printing those
commands. If the checkout is deliberate, such as a branch you mean to follow, the
commands are below.

#### Re-reading a clone's whole history

`LOST`, `OLD DATA` and `SHALLOW` need this. A normal sync only reads commits
dated since the newest one stored, so it can't repair older rows. Once the
checkout is right, `kgit integrity` prints the two commands, using the Python
that kospex is installed in:

```bash
python -c 'import sys; from kospex_core import Kospex; Kospex().sync_repo(sys.argv[1], from_date="1970-01-01T00:00:00Z")' PATH
kospex sync-metadata -force -repo PATH
```

This adds and updates commits and removes none. On a large repository it takes a
while.

#### The clone itself

**`NO CLONE`**: nothing is at the recorded path.

- You still want the repo: clone it again with `kgit clone URL`.
- You don't: remove its data, checking what would go first.

```bash
kreaper delete-repo -repo_id REPO_ID -dry-run
kreaper delete-repo -repo_id REPO_ID -yes
```

**`MOVED`**: the clone's `origin` gives a different repo id from the one stored,
so syncs now go to the new id.

- The URL is wrong: correct it with `git -C PATH remote set-url origin URL`.
- The repo really has moved: sync it under the new id with
  `kospex sync-directory PATH`, check the new id's data, then delete the old id
  as for `NO CLONE`. Deleting removes everything stored under the old id.

**`SHALLOW`**: the history is cut off.

```bash
git -C PATH fetch --unshallow
```

Then re-read the whole history.

**`NOT CHECKED`**: the remote or the clone couldn't be read, so nothing is known
either way. The message says why. To see the error yourself, run
`git -C PATH ls-remote origin` for the remote or `git -C PATH log -1` for the
clone. Usual causes are expired credentials, no access, a repository that was
deleted or renamed on the server, and a remote with no default branch.

#### What is checked out

**`DETACHED`**: a tag or a single commit is checked out, so a pull has nothing to
follow. If you pinned it there on purpose, leave it.

```bash
git -C PATH status                  # says which tag or commit
git -C PATH branch NAME HEAD        # only if the message says commits are on no branch
git -C PATH switch BRANCH
kgit pull REPO_ID
kgit integrity REPO_ID
```

With `--offline` the `switch` command names the default branch the clone last
knew, which may be out of date.

**`NO UPSTREAM`**: the branch tracks nothing, so it can't be pulled. Either switch
to the default branch (`git -C PATH switch BRANCH`), or say what this one tracks
(`git -C PATH branch --set-upstream-to=origin/NAME`).

**`GONE`** and **`BRANCH`**: the tracked branch was deleted, or isn't the remote's
default.

```bash
git -C PATH fetch --prune origin
git -C PATH remote set-head origin --auto
git -C PATH switch BRANCH
kgit pull REPO_ID
kgit integrity REPO_ID
```

The last step matters: the new branch can hold commits older than the newest
stored one, which then show as `LOST`. Commits that were only on the old branch
show as `NOT IN HEAD`.

If you meant to follow a branch other than the default, `BRANCH` will keep being
reported.

**`REWRITTEN`**: the remote dropped commits that the clone still has. This
happens when a secret or other sensitive content is removed, and also with an
ordinary rebase, squash or force-push. See what was dropped before changing
anything:

```bash
git -C PATH log --oneline '@{upstream}..HEAD'
```

Then move the clone to the new history. **This discards the commits listed**, so
if `LOCAL` is reported too, save your own work first.

```bash
git -C PATH reset --hard '@{upstream}'
kgit pull REPO_ID
kgit integrity REPO_ID              # expect NOT IN HEAD
```

If sensitive content was removed, delete the clone and clone it again instead: a
reset leaves the old commits in the clone's files until git discards them.

Before any fetch, a rewritten remote only shows as `BEHIND`. `kgit pull` then
skips the repo because it can't fast-forward, and the next check says
`REWRITTEN`.

**`LOCAL`**: the clone has commits the tracked branch never had. Push them if
they belong on the remote. If not, keep them on another branch if you want them
(`git -C PATH branch NAME HEAD`), then
`git -C PATH reset --hard '@{upstream}'`. Any that kospex had stored then show as
`NOT IN HEAD`.

#### Catch up

**`BEHIND`**: the remote has newer commits. Run `kgit pull REPO_ID`. If it is
skipped because it can't fast-forward, run `kgit integrity` again and deal with
`REWRITTEN` or `LOCAL`.

**`NOT SYNCED`**: the commits are in the clone but not yet in the database,
usually because the clone was pulled without a sync. Run `kgit pull REPO_ID`, or
`kospex sync-directory PATH` to sync without contacting the remote.

#### Repair the database

**`LOST`**: commits a normal sync will skip, because they are dated before the
newest one stored. A branch merged later brings these, and a sync that stopped
partway leaves them. Re-read the whole history.

**`OLD DATA`**: see [how it is detected](#how-old-data-is-detected). Re-read the
whole history. If some rows remain afterwards and `NOT IN HEAD` is also reported,
they are commits the clone no longer has on this branch, which a re-read can't
reach: handle them as below.

#### What is left over

**`NOT IN HEAD`**: the database has commits that the checked-out branch doesn't.
The clone may be on another tag or branch than the one synced, or history was
rewritten.

1. Check what is checked out, with `git -C PATH status`. If it is wrong, switch
   back and the finding goes.
2. The finding gives a count, not the commits. To list them (the database is
   `~/kospex/kospex.db` unless you have configured another):

```bash
sqlite3 ~/kospex/kospex.db "SELECT hash FROM commits WHERE _repo_id = 'REPO_ID'" | sort > stored.txt
git -C PATH rev-list HEAD | sort > head.txt
comm -23 stored.txt head.txt                    # stored, but not on this branch
git -C PATH branch -a --contains HASH           # does another branch still have one?
```

3. If they should no longer be counted, remove the repo's commits and read them
   again from the clone:

```bash
kreaper delete-repo -repo_id REPO_ID -table commits -dry-run    # what would go
kreaper delete-repo -repo_id REPO_ID -table commits -yes
kreaper delete-repo -repo_id REPO_ID -table commit_files -yes
kgit pull REPO_ID
```

Leaving them is a valid choice: they still count in developer figures.

kospex stores authors, dates, file paths and line counts, not file contents or
commit messages. Removing commits this way is not secure erasure: other tables can
still name a removed file, and so can database backups. Deleting the repo from
every table (`kreaper delete-repo` without `-table`), then syncing a new clone,
removes it from the live database's tables.

### How `OLD DATA` is detected

kospex records how many parents each commit has, which is how it tells a merge
(more than one) from an ordinary commit. Versions before 0.1.0 never filled this
in, so their rows have no value. `OLD DATA` is a count of the repo's stored
commits where it is missing:

```sql
SELECT COUNT(*) FROM commits WHERE _repo_id = 'REPO_ID' AND parents IS NULL;
```

A first commit has no parents and is stored as `0`, so it isn't counted. The
version is inferred from the missing value; kospex doesn't record which version
stored a row. Pulling after an upgrade doesn't fill it in, because an
incremental sync doesn't revisit stored commits. See
[Refreshing data](refreshing-data) for what else differs in those rows.

**The remote** is asked with `git ls-remote`, one call per repository, so a large
estate takes minutes. With `--offline` nothing is asked, and `GONE`, `BRANCH` and
`BEHIND` can't be seen: a clone whose remote changed its default branch looks
healthy on disk.

Only the checked-out branch is compared, as sync reads only that.

