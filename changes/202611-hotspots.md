# Hotspots: remove the command, fix the page

Status: thinking and direction, not an implementation spec. Nothing here is built.
Related: #518 (`kospex hotspot` crashes, and saves by default).

A hotspot is a file that changes often and is hard to change.

## Direction

1. Remove `kospex hotspot` and its README row. Keep the tables. Closes #518.
2. Fix kweb's `/hotspots/{repo_id}`.
3. Fill `file_metadata.authors` and `commits`, probably out of band.

## What `kospex hotspot` set out to do

It dates from the initial MVP (2023-09-07). The write has apparently been broken since
`Location` was renamed to `Provider` (4c99103, 2024-01-12). It ranks and scores nothing.

| Idea | Keep? |
|---|---|
| Per-file commit and author counts on `file_metadata` | Yes, computed for all files in one query, not one per file |
| A snapshot per commit (lines, files, commits, authors) in `repo_hotspots` | As an idea, below |
| Refuse to run when the checkout and the database differ | Not needed if counts come from the database |
| The code | No |

**Snapshots.** One `repo_hotspots` row per commit hash would show how a repository's size
changes over time. Past line counts come from scc on a checkout, so they cannot be rebuilt
from the database alone. The code had a TODO to count only the commits up to the snapshot's
point in time, which any version of this would need.

## Problems with `/hotspots/`

Seen on the kospex repository itself (708 rows listed, 644 current files):

- **Renamed files are split.** `kospex_utils.py` (40 commits, to July 2024) and
  `src/kospex_utils.py` (41 commits since) are listed separately.
- **Files that no longer exist are listed.** 64 rows have no current file. This count
  includes old names of renamed files. They show blank lines and language, and a
  complexity of 0, which reads as a real value.
- **`None` is printed** for files with no line count (9 rows).
- **The page never names the repository.**
- **Ranking is by commits only**, though the page says commit frequency and complexity.
  `CHANGELOG.md` comes top.
- **Every row is sent at once** (3 MB for this repository). Not tried on a large one.

From reading the code, not tested: authors are counted by raw email, bots are included
(they are a signal, so flag rather than drop), and there is no recent time window.

## Fixes

### Renames

No migration is needed to find them. `commit_files.path_change` records the rename on the
commit that made it, and `file_path` holds the new path:

```
file_path:   src/kospex_utils.py
path_change: kospex_utils.py => src/kospex_utils.py
```

Follow the chain and add the commits together. Authors must be counted distinct across
all the paths' commits, not summed per path.

Cases to handle: chains of renames, a new file later reusing an old path, and a move git
saw as a delete plus an add (no `path_change`, so it stays split).

### Deleted files

After renames are merged, a path with no `latest = 1` row in `file_metadata` no longer
exists. Hide these, or show them only on request. No migration needed.

### Lines and complexity

- Lines come from scc, which does not count a language it does not know. Show
  "not counted", not `None`.
- Complexity should read "not rated" for files such as Markdown. Markdown, JSON, YAML,
  HTML, SQL and CSS all have a maximum of 0 in the data checked. Decide by language, not
  by the value, because a Python file can really score 0.

### Filters

Filtering by language alone would hide dependency files that matter. Dependency files
already carry a `dependencies` tag in `file_metadata.tech_type`.

There is no ready-made tag for "code" or "docs": 632 of the 644 current files had an empty
`tech_type`. Those groups would have to come from `Language`. A starting set: code,
dependency files, docs, all.

### Ranking

Sort or score on commits and complexity together, so that files with no rating do not
crowd out code. The formula is undecided.

## Stored counts: `authors` and `commits`

Both columns exist and are never filled (620,948 rows in one database, all empty).

- Compute out of band, so a sync does not hold the write lock longer (#305, #517).
  `kospex rebuild` is the likely home: it already recomputes derived data without
  re-syncing, for a repo, org, server or everything.
- From reading the code, not tested: an unchanged file keeps its row, and so its counts,
  across a sync. A changed file gets a new row with empty counts until the next rebuild.
- The page must show empty as "not yet calculated", not 0.
- The counts need the same rename handling as the page. Put that in one place.

## Tables and migrations

None needed for anything above. If working out merged tallies on each request proves too
slow on large repositories, storing them would justify a table. Measure first.
`file_hotspots` is defined in `kospex_schema.py` but was not present in the database
checked, so using it needs a migration (add columns in the migration only).

## Open questions

- Which time window should the page default to?
- Hide deleted files, or offer them as a filter?
- Is size over time (snapshots) wanted at all?
- If the CLI should show hotspots again, it should be a read-only view over the same
  query as the page.
