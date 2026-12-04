# Epoch columns for commit dates

**Status: under investigation.** Nothing is decided or built. Started 2026-12-05.
Related: #539 (cutoffs compare `committer_when` as text), #154 (sorting, fixed).

## Question

`commits.author_when` and `commits.committer_when` are ISO-8601 text carrying each
commit's own UTC offset. Should kospex also store `author_epoch` and
`committer_epoch` (integer seconds, UTC) and query those?

Keeping the text columns is assumed: they hold the original offset. Support for
other databases is not a current aim.

## What is wrong today

A text comparison reads the local clock time and ignores the offset. Over all
synced repos in one database (1,529,916 commits, 412 repos), a 90-day cutoff had
65 commits counted that were too old and 16 recent ones missed. All were within
hours of the cutoff.

## Inventory (`src/`, at 0.6.2)

Line numbers will drift. `git_duckdb.py` and `git_ingest.py` are unused and left out.

### 1. Cutoffs compared as text: wrong (#539)

| Where | Function |
|---|---|
| `kospex_core.py` | `get_one`, `summary` |
| `kospex_query.py` | `summary`, `commits` (`before` / `after`), `active_devs`, `developers`, `active_developer_set`, `_commit_people`, `active_devs_by_repo`, `email_domains`, `developer_tech` (`year`), `commit_stats`, `author_commit_aggregates`, `update_developer_stats`, `update_developer_file_stats` |

### 2. Text sorted in Python: wrong first and last dates

`summarise_dev_commits` and `summarize_by_language` call `sorted()` on
`committer_when` strings (reached from `developer_tech`, used by
`krunner developer-tech`). Found by reading the code, not reproduced. Not
covered by #539 as written.

### 3. Correct, but converts every row

- `MIN` / `MAX` / `ORDER BY` over `CAST(strftime('%s', ...))`: `get_hash`,
  `get_latest_commit_datetime` (in `kospex_core.py` and `kospex_git.py`),
  `repos_by_author`, `repos`, `orgs`, `commits`, `latest_commit_file_map`,
  `get_last_commit_file`, `active_developers`, `authors_by_repo`,
  `author_summary`, `author_tech`, `author_languages`, `from_commits`, and
  anything using `select_latest_date` / `select_earliest_date`.
- `julianday()` comparisons: `commit_ranges`.
- Loose text test then `julianday()`: `_window_filter`. The pattern to copy if no
  column is added.

### 4. `date()` comparisons: correct to the day

`active_developers`, `repo_author_emails`, `author_last_active`. `date()` applies
the offset first. They cannot use an index on the text.

### 5. Other places the dates live

- One writer of `commits`: the upsert in `kospex_core.py` `sync_repo`.
- `commit_files.committer_when` and `file_metadata.committer_when` are copies,
  read by `get_last_commit_file`, `get_file_authors`, `krunner dependencies`,
  `krunner devs-by-tag` and kweb `/osi/`.
- `developer_stats` stores normalised first / last values and a 90-day count.
- Indexes `idx_commits_repo_author_when` (migration 0011) and
  `idx_commits_merge_authors` (0015) include the text columns.
- Templates and CLI output display the text. No change expected.

## Measurements

A 90-day count grouped by repo and author, on a scratch copy of the commits
table, median of 5 runs, SQLite 3.54:

| Approach | All repos | Largest repo (267k commits) | Correct |
|---|---|---|---|
| Text comparison (today) | 149 ms | 22 ms | no |
| `julianday()` only | 195 ms | 30 ms | yes |
| Loose text test, then `julianday()` | 138 ms | 21 ms | yes |
| Expression index (not used by the planner) | 384 ms | 61 ms | yes |
| `committer_epoch` with two indexes | 38 ms | 1.5 ms | yes |

Size: commits table and indexes about 810 MB. The column added about 58 MB, and
indexes `(committer_epoch, _repo_id, author_email)` and
`(_repo_id, committer_epoch, author_email)` about 216 MB together. Backfilling
one column took under 3 seconds (index builds not included).

Limits: one query shape, covered by the index, one machine, warm cache. Queries
that aggregate all of a repo's commits and test the cutoff inside `SUM(CASE ...)`
will not read less with an index. `author_epoch` was not measured.

### Single-column or composite indexes

Same query, run later (so a slightly different cutoff). SQLite generally uses one
index per table in a query, so single-column indexes do not combine.

| Indexes | Size | All repos | Largest repo |
|---|---|---|---|
| Three single: epoch, repo, email | 132 MB | 215 ms | 35 ms |
| Epoch only | 20 MB | 1313 ms | 374 ms |
| `(_repo_id, committer_epoch, author_email)` | 108 MB | 38 ms | 1.5 ms |
| `(committer_epoch, _repo_id, author_email)` | 108 MB | 39 ms | 363 ms |
| Repo first, no `ANALYZE` statistics | 108 MB | 88 ms | 1.4 ms |
| Epoch first, no `ANALYZE` statistics | 108 MB | 39 ms | 341 ms |

One composite index with the repo first serves both scopes. Its 38 ms across all
repos relies on skip-scan, which needs `ANALYZE` statistics. kospex never runs
`ANALYZE`, so expect 88 ms unless that changes.

## Why both columns

Group 4 and `repo_author_emails` use author time for "active" and group 1 uses
committer time. The two offsets differ on 285,028 commits (19%), and the two
UTC days differ on 254,817.

## Constraints

- SQLite 3.26: no generated columns (3.31), so plain columns that sync fills in.
- A migration (add and backfill). Existing databases are not auto-migrated, so
  new queries fail until `kospex upgrade-db -apply`.
- Add the columns in the migration only, not in `kospex_schema.py`.
- Semicolons in migration SQL comments split statements.
- Some dates cannot be parsed: 4 commits had an offset of `+518:00`. Their epoch
  would be NULL, and `julianday()` already returns NULL for them.
- `developer_stats` needs `kospex rebuild developer-stats` after queries change.

## Options

1. **Query-only fix.** Use the `_window_filter` pattern in groups 1 and 2. No
   migration, fixes the bugs, speed about as today.
2. **Epoch columns.** Migration, then move groups 1 to 4 over. Faster filtering
   and one way to compare dates.
3. **1 then 2.** Ship the bug fix first, then the columns.

Leaning, not decided: 3, if #539 should be fixed soon. Otherwise 2.

## Open questions

- Should "active" mean author time or committer time? Both are in use.
- Do `commit_files` and `file_metadata` need epoch columns too?
- Which indexes do the real queries need? Check with `EXPLAIN QUERY PLAN`.
- What do `before` / `after` callers pass, and in which time zone?
- Should unparseable dates be left NULL, or repaired at sync?
- Do time-bucketed views (`commit_history`, which groups in UTC) stay as is?

## Next steps

1. Reproduce group 2.
2. Time the key person, bus factor, `developers` and `repos` queries both ways.
3. Choose an option, then update #539 or raise a follow-up issue.
