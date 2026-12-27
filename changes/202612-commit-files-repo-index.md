# An index on `commit_files` led by `_repo_id`, and developer lookups through `developer_stats`

Status: **proposed.** Nothing is built and nothing is decided. Measured 2026-12-27 on a
copy of a 5.5 GB database (413 repositories, about 8.9M `commit_files` rows). Related:
#375 (`/file-collab/` scans `commit_files`), #492 (the developer page takes seconds),
#512 (files a developer committed in a language), and `changes/202611-hotspots.md`
(rename lookups).

## Question

`commit_files` has one index, its primary key `(hash, file_path, _repo_id)`. Any query
that filters it by `_repo_id`, or by a repository's file path, therefore reads the whole
table. Would an index led by `_repo_id` pay for its size, and what would it let us build?

## What is slow today

- **The file-metadata step of every sync.** `latest_commit_file_map(repo_id)`
  (`src/kospex_query.py`) filters `commit_files` by `_repo_id` and ranks each file's
  commits. The plan is `SCAN commit_files`. It costs the same for a 100-commit repository
  as for a huge one, and it grows with the table. It runs between "get_repo_files executed
  in ..." and "Wrote N file_metadata rows" in `kgit clone` and `kgit pull`.
- **Anything that joins `file_metadata` to `commit_files` by path.** The join key is
  `(_repo_id, file_path)`, and the primary key cannot seek on that, so each file scans.
- **The developer page.** `/developers/?author_email=` runs `repos_by_author` (a
  `LOWER(author_email)` filter that cannot use an index, so it scans `commits`) and
  `author_languages` (every `commit_files` row the developer touched, grouped in Python).

## Measurements

Copy of the database, warm cache unless stated. A query that ran over 120 seconds was
stopped.

| Query | No new index | Index A | Index B |
|---|---|---|---|
| `latest_commit_file_map`, a small repository | 0.88s | **0.01s** | 0.50s |
| `latest_commit_file_map`, 4,768 files | 0.85s | **0.07s** | 0.57s |
| Top 100 files by distinct authors, one repository, one language | 19.0s | **0.03s** | 0.03s |
| Top 100 files by distinct authors, one language, whole estate | over 120s | **1.15s**, then 0.47s | 0.59s |
| Renames of one repository (131k rows) | 0.85s | 1.00s | 1.05s |

- **A** is `(_repo_id, file_path)`. **B** is `(file_path, _repo_id)`.
- Either index adds **922 MB** (5,517 MB to 6,439 MB, +17%) and builds in 11 to 15 seconds.
- The rename lookup does not gain: it reads 131k rows either way. The partial index in
  `changes/202611-hotspots.md` is the better fit for it.

### A developer's files in one language

A developer with 2,011 commits in three repositories, 373 (repository, file) pairs in
Python. The repository list comes from `developer_stats`, which has all 413 repositories
(100,227 `ALL_TIME` rows) and matched `commits` exactly for this developer.

| Approach | Time |
|---|---|
| One query over every repository, no new index | 0.47s warm, 4.9s cold |
| One query over every repository, index A, no statistics | 15 to 24s (unstable) |
| One query over every repository, index A, after `ANALYZE commit_files` | 1.04s |
| Repository list from `developer_stats`, then one query per repository, index A, no statistics | 0.40 to 0.46s |
| The same, after `ANALYZE commit_files` | **0.01 to 0.02s** |

The single query over every repository is unstable with the index, and `ANALYZE` changes
its plan. Asking for one repository at a time, with the repository id known, is stable.
Narrowing the single query with `c._repo_id IN (SELECT _repo_id FROM developer_stats ...)`
was slower than not narrowing it (1.86s against 0.47s), so the narrowing has to be one
query per repository.

### The developer page today

Timed as the page's two queries, on the real database:

| | First load (cold) | Second load |
|---|---|---|
| `repos_by_author` | 3.33s | 0.22s |
| `author_languages` | 6.84s | 0.21s |
| Same figures from `developer_stats` | 0.19s | 0.01s |

The repository table (`repos_by_author`) can be read from `developer_stats`: its
`total_commits`, `first_commit` and `last_commit` matched for the sample developer. That
removes about 3 seconds of the cold load. `author_languages` was not changed in these
tests, so the rest of the cold load is unmeasured.

## Proposed approach

1. **Add index A**, `commit_files(_repo_id, file_path)`, as a migration. A new database
   builds it from the baseline schema, as for every migration.
2. **Run `ANALYZE commit_files` after creating it**, in the migration's Python step, and
   say in the docs that it should be refreshed after very large syncs. Without statistics
   the planner picked a plan 15 to 50 times slower for one query.
3. **Take a developer's repository list from `developer_stats`**, then query one
   repository at a time with its id. This is the shape for the drill-down below.
4. **Read the page's repository table from `developer_stats`** instead of scanning
   `commits`, once case handling is settled (see open questions).

### Queries this would help

| Query | Where | Measured |
|---|---|---|
| Each file's last commit | `latest_commit_file_map`, in every sync | yes: 0.9s to 0.01 to 0.07s warm |
| Top files by authors or commits, by language or type | not built yet | yes: 19s to 0.03s, over 120s to about 1s |
| Which files a developer changed, in a language | #512 and the drill-down below | yes: 0.01 to 0.02s per repository |
| `/file-collab/` pages | #375 | no |
| Distinct files per repository (`developer_stats_totals` leaves it out for this reason) | rebuild logging | no |
| Hotspots, files by language with commit counts | `changes/202611-hotspots.md`, later stages | no |

Not helped: `update_developer_file_stats` (already seeks by hash), the rename lookup, and
the developer-files query across all repositories in one statement.

## Drill-down: which Python files this developer has modified

The page links each language row (and each repository row) to a view that lists the
developer's files: repository, path, commits, first and last change. Built from the
per-repository query in the measurements:

1. Repositories from `developer_stats` for the email.
2. For each, join `commits` (this author), `commit_files` and current `file_metadata`
   (`Language`, `latest = 1`), grouped by path.
3. Deleted or moved files are not in `file_metadata`. The view should either show them,
   marked, or say that they are left out (`author_languages` today counts them, by naming
   each historical path).

With the index this is a few milliseconds per repository, so it can run on request
without a stored table.

## Later: search developers by tag

The direction is from the files to the people: find the files that carry a tag, then the
commits that touched them, then their authors. Tags live in `file_metadata.tech_type`, a
pipe-delimited string such as `|npm|dependencies|`.

1. `file_metadata` rows with the tag (`latest = 1`): about 593k rows, so cheap to filter.
2. For each (`_repo_id`, `Provider`), the `commit_files` rows for that path. This is the
   step that needs index A (or B, when the search is by path across repositories). The
   primary key leads with `hash`, so it cannot seek on a path.
3. `commits` by `(_repo_id, hash)`, which is the primary key, then group by `author_email`.

This is the same join as the top-files ranking above (over 120s without the index, about
1s with it), so the tag search is a further reason for the index.

How much it can find depends on how many files are tagged. In the measured database
559,975 of 592,966 current rows (94.4%) have no tags (`|||`), and about 33k carry one.
`|npm|dependencies|` (11,106), `|binary|image|` (8,506) and Gradle build files (1,796) are
the largest groups. So a tag search works well for dependency files and workflows, and
cannot answer "who works on the API layer". That is a coverage question for panopticas,
not for the index.

Developers also appear in `developer_stats` per repository, which can narrow a tag
search that starts from a known repository set.

## Cost and risk

- **922 MB, +17%.** A covering index on `commit_files` was rejected at about 1 GB in
  migration 0011. This one is not covering, and it serves several queries.
- **Write cost is not measured.** Every sync inserts into `commit_files`, so every
  insert now updates one more index. Measure a large sync before shipping. Migration
  0011 measured commit upserts 26% slower for its index.
- **Planner choice.** With statistics, the planner changed which table it scans first for
  the developer query, and it was slower (1.1s against 0.47s warm). The per-repository
  shape avoids this, but any new query over many repositories needs its plan checked.
- **Cold-cache figures are worse than these.** The copy is warm after the copy step. A
  real first load is the figure users see.

## Alternatives considered

- **Index B** `(file_path, _repo_id)`: the same size, and only partly helps the sync step
  (0.5s). It would help a lookup by path across repositories, which nothing needs yet.
- **No index, change the query.** `latest_commit_file_map` could be limited to files from
  `get_repo_files`, or skipped when no commits were added. It avoids the size but not the
  scan, and does not help the file rankings.
- **A stored per-file table** (authors and commits per file, filled by `kospex rebuild`).
  Keeps reads cheap and the index small, at the cost of a table to keep current. It is the
  later stage in `changes/202611-hotspots.md`.
- **An index on `commit_files(hash)`.** Not needed: the primary key already leads with
  `hash`, so every lookup by hash seeks (the plans above show
  `sqlite_autoindex_commit_files_1 (hash=?)`). A second index on `hash` alone would only
  add size. If another proposal is for that index, this finding is the reason to drop it.
- **A small index on `developer_stats(author_email)`.** The primary key leads with
  `_repo_id`, so a lookup by email scans 100k rows in about 25ms. Not needed yet, and
  cheap if it is.

## Open questions

- The write cost of the index on a sync of a very large repository.
- Whether `ANALYZE` should be run by the migration only, or also by `kospex db` as a
  maintenance step.
- Email case. `repos_by_author` matches `LOWER(author_email)`. `developer_stats` holds
  every email in lower case in this database (no mixed-case rows), but a mixed-case email
  in `commits` would not match exactly. Decide whether sync should store them lower case.
- How the page should treat repositories that are not synced to `developer_stats` yet.
- Whether the drill-down includes files that no longer exist.

## Next steps

1. Measure sync write cost with and without the index on a large repository.
2. Time the whole developer page, not only its two queries, on the real database.
3. If it holds, write the migration (next number after the highest in
   `src/kospex/db/migrations/`), the `ANALYZE` step, and a test that the migration applies
   to a fresh database.
4. Build the drill-down, then change `repos_by_author` to read `developer_stats`.
