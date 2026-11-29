# Hotspots: remove the command, fix the page

Status: thinking and direction. The first stage is built (see below), the rest is not.
Related: #518 (`kospex hotspot` crashes, and saves by default).

A hotspot is a file that changes often and is hard to change.

## Direction

1. Remove `kospex hotspot` and its README row. Keep the tables. Closes #518.
2. Fix kweb's `/hotspots/{repo_id}`.
3. Count lines ourselves where scc gives none.
4. An out-of-band hotspots rebuild that stores per-file results.
5. Later, not in the MVP: query-driven views for an org or server.

## First stage: remove the command, tidy the page

The page still works from live queries.

- `kospex hotspot` and its README row are removed. The tables are kept.
- Complexity reads "not rated" and a missing line count "not counted". This is decided
  when the page is drawn: the database still holds 0. A non-zero value is always shown.
  The languages are listed in `kospex_web.UNRATED_LANGUAGES`.
- Deleted files are hidden, with a "Show deleted files" link. Until renames are merged,
  old names of renamed files count as deleted.
- The page has breadcrumbs, and its headings say what the figures cover.
- A Code column sits beside Lines, which is total lines. It is scc's figure, so a count
  of our own, which fills `Lines` only, leaves it "not counted".

Not done: a row limit, a language filter beyond the table's search box, rename merging,
and our own line counts.

Possible later: store `NULL` for the complexity of an unrated file, in the file metadata
step, so that other readers of `file_metadata` get the same answer as the page.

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

After renames are merged, a path in `commit_files` with no `latest = 1` row in
`file_metadata` no longer exists. Hide these by default, with a "Show deleted files"
filter.

On the kospex repository the current `file_metadata` rows matched `git ls-files` exactly
(644 each), so the test is sound there. A repository with commits but no current file
metadata would show every file as deleted. The database checked had none, but the rebuild
should refuse that case.

### Lines and complexity

- Where scc gives no count, count the lines ourselves.
- Skip binary files and show "not counted" for them, never `None`.
- Complexity should read "not rated" for files such as Markdown, and for any file scc did
  not analyse. Markdown, JSON, YAML, HTML, SQL and CSS all have a maximum of 0 in the data
  checked. For files scc did analyse, decide by language, not by the value, because a
  Python file can really score 0.

How often there is no count today (current files):

| Scope | Files | No line count |
|---|---|---|
| kospex repository | 644 | 9 (1.4%) |
| One database, 409 repositories | 590,756 | 95,151 (16.1%) |

What those 95,151 are, judged by whether the first 8,000 bytes hold a NUL byte:

| Kind | Share |
|---|---|
| Text | 80.7% |
| Binary | 18.5% |
| Empty | 0.4% |
| Not a regular file on disk | 0.3% |

Most of the text is a language kospex records as `Unknown` (66,168 files), such as
snapshot, baseline and test output files. About 5,800 are JavaScript or TypeScript, which
scc does know. In the three repositories with the most of these, scc's directory walk
left all of them out, yet counted samples when they were named directly. The rule causing
that was not identified.

Notes for building it:

- Counting needs the file on disk, so it belongs in the file metadata step, not in a
  rebuild from the database.
- Our own count goes in `Lines` and fills nothing else. `Code` stays empty, which tells it apart from an
  scc count without a new column.
- Anything that totals `Lines` would change. Those places have not been checked.

### Filters

- "Show deleted files", off by default.
- Language. On its own it would hide dependency files that matter, which already carry a
  `dependencies` tag in `file_metadata.tech_type`.
- Groups: code, dependency files, docs, all. There is no ready-made tag for "code" or
  "docs": 632 of the 644 current files had an empty `tech_type`, so those two would have to
  come from `Language`.

### Time window

All time by default.

### Ranking

Default to commits, which is still an indicator. Sorting by complexity stays available. A
score combining the two is not part of the MVP.

### Breadcrumbs

The page needs them, which also fixes it not naming the repository. Use the shared
`_breadcrumb.html` with the page name "Hotspots".

## Tracking renames

Worth recording somewhere, such as a table of renames or a column on `commit_files`.

`path_change` already marks a rename (it is empty otherwise), so a boolean column would
repeat it. Filtering on it is not quick by itself, because no index on `commit_files`
starts with `_repo_id`:

| Lookup, read-only, 8.9M-row `commit_files` | Time |
|---|---|
| A repository's 130,972 renames | 15 to 19s |
| A repository's 44 renames | 15s |

A partial index would avoid the scan, with no new column:

```sql
CREATE INDEX ... ON commit_files(_repo_id)
 WHERE path_change IS NOT NULL AND path_change <> '';
```

On a scratch copy holding only the repository with 130,972 renames (1.6M rows) it took the
lookup from 0.28s to 0.08s. It has not been tried on the full table. A query must repeat
the same `WHERE` terms to use it, and partial indexes work on SQLite 3.26.

The page's current query already reads every row it needs, so merging renames there can
use `path_change` without any index. A separate table would be worth it for following
chains of renames once rather than on each request.

## Org and server views

Not in the MVP, which covers a single repository.

Listing every file does not make sense above a repository. These views should answer a
query, with a limit, for example:

- the 10 most complex Java files on a server
- the 100 files with the most contributors in an org

A server view has nothing to show until a query is chosen. These rank across many
repositories, so they should read stored results rather than aggregate `commit_files` on
each request. That cost has not been measured.

## Hotspots rebuild

An out-of-band task, so a sync does not hold the write lock longer (#305, #517).
`kospex rebuild` is the likely home: it already recomputes derived data without
re-syncing, for a repo, org, server or everything.

For each repository:

1. Scan all of `commit_files`, which is the only record of deleted files.
2. Merge renames.
3. Mark a file deleted if it has no current `file_metadata` row.
4. Store one row per file: current path, commits, distinct authors, deleted or not, and
   when it was calculated.

Until a repository has been rebuilt, the page works from live queries, within the limits
below.

## Live query timings

`KospexQuery.hotspots()`, the page's current query, on a read-only connection to a
populated database (SQLite delete mode, 8.9M `commit_files` rows). "First" is the first
run in a new process; the operating system's cache was not cleared, so a cold start may be
slower. One run of each.

| `commit_files` rows | Rows returned | Current files | First | Second |
|---|---|---|---|---|
| 992 | 68 | 48 | 0.07s | 0.00s |
| 3,612 | 708 | 644 | 0.35s | 0.02s |
| 27,341 | 7,163 | 493 | 1.18s | 0.08s |
| 881,228 | 84,351 | 36,892 | 20.6s | 14.7s |
| 956,514 | 257,765 | 67,416 | 4.7s | 2.5s |
| 1,641,975 | 367,863 | 81,391 | 12.9s | 7.5s |

Why the fourth row is the slowest was not investigated.

The page as it is, through a local kweb (server time only, not browser drawing):

| Rows | Page size | Time |
|---|---|---|
| 68 | 0.3 MB | 0.04s |
| 708 | 3.1 MB | 0.11s |
| 7,163 | 31 MB | 0.58s |

The three larger repositories were not requested. At about 4.4 KB a row, even their
current files alone would make a page of 160 MB or more (estimated, not measured).

What this means:

- Live queries are fine for small and medium repositories, and may not be feasible for the
  largest.
- The page needs a row limit applied on the server. Hiding deleted files is not enough by
  itself, and a limit does not shorten the aggregation.
- Rename merging and the deleted-file test add work that these timings do not include.
- In delete journal mode a query this long can make a writer fail with `database is
  locked`, because writers wait 5 seconds. WAL avoids that.

`file_metadata.authors` and `commits` exist and are never filled (620,948 rows in one
database, all empty). The rebuild can fill them for current files. They cannot hold
deleted files, which is why the results need a table of their own.

## Tables and migrations

Finding renames and deleted files needs no schema change, but storing the results does.
`file_hotspots` is defined in `kospex_schema.py` but is not created in a database, and has
no column for deleted files. A migration would create it, or a new table, with the columns
the rebuild stores. Declare them in the migration only.

Stored totals are all-time. A later time window would need its own query or its own rows.

## Questions answered

- Which time window should the page default to? **Answer: default: to all time**
- Hide deleted files, or offer them as a filter? **Answer: Offer as a filter like "Show deleted files"**
- Is size over time (snapshots) wanted at all? **Answer: possibly, MVP fix just current state**
- If the CLI should show hotspots again, it should be a read-only view over the same
  query as the page. **Answer: Yes, read-only**

- How should commits and complexity combine into a ranking? **Answer: default to commits,
  that's still an indicator**
- Are org and server views in the first version? **Answer: repo only for MVP**
- Should our own line counts go in `Lines` or a separate column? **Answer: use Lines**
- Should the page work from live queries until a repository has been rebuilt? **Answer: yes,
  use live queries, and time it, as it may not be feasible on some repos**

## Still open

- How many rows should the page show by default?
- Above what size should the page ask for a rebuild instead of querying live?
- Which org and server queries come first, after the MVP?
