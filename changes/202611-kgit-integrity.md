# `kgit integrity`

## Why

kospex can hold an incomplete or out-of-date picture of a repository while every
date on it looks healthy:

- an incremental sync picks commits by date (`--since`), so it skips older-dated
  commits that arrive later, such as a long-lived branch being merged (#306);
- a sync that stops partway leaves the older commits missing;
- the remote's default branch changes, and the clone keeps following the old one
  (#401), or fails to pull once the old one is deleted (#513).

`kgit pull --check` answers a different question: which clones need a pull. It is
unchanged.

## What it does

```
kgit integrity REPO_ID | --all | --org ORG | --server SERVER [--offline] [--no-prompt]
```

It checks two links, remote to clone and clone to database. Both are needed: a
clone on the wrong branch can match the database exactly.

| Finding | Meaning | Needs more than a pull |
|---|---|---|
| `NO CLONE` | nothing at the recorded path | yes |
| `MOVED` | the clone's origin now gives another repo id, so sync stores it elsewhere | yes |
| `SHALLOW` | the clone's history is cut off | yes |
| `DETACHED` | no branch is checked out | yes |
| `NO UPSTREAM` | the branch tracks nothing on a remote | yes |
| `GONE` | the tracked branch was deleted on the remote | yes |
| `BRANCH` | the clone isn't on the remote's default branch | yes |
| `REWRITTEN` | the remote dropped commits the clone still has | yes |
| `LOCAL` | commits that aren't on the tracked branch | yes |
| `BEHIND` | the remote has commits the clone doesn't | no |
| `LOST` | commits in the clone that a normal sync will skip | yes |
| `NOT SYNCED` | commits in the clone the next sync will add | no |
| `NOT IN HEAD` | stored commits the branch no longer contains | yes |
| `OLD DATA` | rows stored by a kospex older than 0.1.0 | yes |
| `NOT CHECKED` | the remote or the clone couldn't be read | yes |

The exit status is 1 when any repository needs more than a pull, so a scheduled
run can act on it.

## Decisions

- **Hashes are compared, not counts.** Missing commits and commits left over from
  a rewrite cancel out in a count. Comparing 409 repositories (1.5M commits) took
  23 seconds, so there is no need for a count-first shortcut.
- **`LOST` is what sync would really skip.** The missing commits are compared with
  what `git rev-list --since=<newest stored>` returns, the window an incremental
  sync uses.
- **The remote is asked** (`git ls-remote`), because a clone doesn't learn that its
  remote's default branch changed. `--offline` skips this and says so.
- **Report only.** It prints commands and runs none of them: nothing is written to
  the database, and nothing is fetched, switched or pulled.
- **Branch names are untrusted.** A name git could read as an option gets no
  commands. A detached HEAD with commits on no branch is told to name them first.
- **Rewritten history is told apart from local commits** using the
  remote-tracking ref's reflog (the last 50 fetches): a commit that was on the
  branch at an earlier fetch was dropped by the remote. A pruned reflog reads as
  `LOCAL`. Stored commits are never removed by this command.
- **No re-sync commands on a wrong checkout.** A re-sync reads only what is
  checked out, so `LOST`, `OLD DATA` and `SHALLOW` hold those commands back while
  `DETACHED`, `NO UPSTREAM`, `GONE`, `BRANCH`, `REWRITTEN` or `LOCAL` stands.
- **Offline switch suggestions** come from the clone's `origin/HEAD`.
- **Remedies are in `docs/kgit.md`**; the command links to them.
- **HEAD only**, as sync is.

## Not included

- `--repair`.
- Checking `developer_stats` against `commits` (#357).
- Preventing losses: that is #306 (select commits by hash) and #305 (one
  transaction per sync).

## Files

- `src/kospex/integrity.py`: the checks.
- `src/kgit.py`: the command.
- `tests/test_integrity.py`.
- `docs/kgit.md`, `CHANGELOG.md`.
