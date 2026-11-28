# /repos/: a Present column

Status: first version, to be adjusted once seen. Follows `202611-repos-page-status-circles.md`.

## Intent

"Active devs" counts commits to that repo only, so it is 0 on every stale or dormant
repo. For maintenance the useful question is whether anyone who wrote the code is still
around to ask.

## Behaviour

```
Repo           Last seen  Active devs  Present
acme/api              12            4        6
acme/legacy          412            0        3     <- opens those authors
acme/old-tool        900            0   [Orphaned]
acme/bot-only        300            0   [No authors]
```

- **Present** is the number of the repo's authors who committed somewhere in the last
  365 days.
- The rules are those of `/orphans/` and `kospex orphans`: authors of non-merge commits,
  bots excluded, and "somewhere" is any synced repo, whatever the page's scope.
- "Orphaned" and "No authors" are yellow pills, like "Unknown" advisories.
- The column shows whichever status circle is open.
- The figure is cached until the next sync, or for up to an hour. The authors page is not
  cached, so just after midnight UTC the two can differ until the cache expires.
- A number opens `/developers/present/{repo_id}`. Under the heading, a pill gives the
  repository's own status. The table lists those authors, most recent first: their status
  (Active, Aging or Stale, from their latest commit anywhere), email, and the days since
  that commit.
- `/orphans/` renames its "Active" column to "Recent". The CLI and CSV are unchanged.

The developer line above the table differs on purpose for now: it counts bots and merge
authors, and looks only within the page's scope.

## Approaches

| Approach | For | Against |
|---|---|---|
| **A. Column on `/repos/` (chosen)** | Where the repos already are | A second place showing orphan figures |
| B. Add status circles and clickable counts to `/orphans/` | One place for orphan figures | Two pages to move between. To explore after A |

## Implementation

- `kospex.orphans.present_authors()` lists the people, from the same two queries as the
  count, so the list and the number agree.
- `/repos/` takes the count and status from `KospexQuery.get_orphans()`.
- No migration.
