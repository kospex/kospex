# Changelog

The format of this changelog is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)

## Unreleased

### Added

- **`krunner osi -type` scans one file type.** `krunner osi -all -type go.mod` (or a scope)
  parses only that type's files, using the labels the `/osi/` summary shows. Other files'
  saved rows, their entries in the extraction record and the repo's examined time are left
  as they were, and the CSV export carries the type in its name, so a full `-all` export
  is never overwritten. It cannot be combined with `-next`
  ([#578](https://github.com/kospex/kospex/issues/578)). On a filtered `/osi/` view,
  "show how" under the "not yet scanned" line gives this command for that view's type,
  with the label quoted for the shell; it is only ever a type kospex knows.

- **`kospex sca -dependabot` shows what it is doing.** It prints `Enriching N alerts from
  FILE...` when it starts, reports `25 of N alerts enriched...`, and on a terminal prints
  a line of dots above each report, one for each request that goes to deps.dev or OSV
  (none for a lookup served from the cache).

### Changed

- **`/osi/` no longer lists every dependency file on a large estate.** Above 500 files
  the Individual Files table is replaced by a note; the status counts, coverage and the
  file type summary are unchanged, and a single repository still lists its files. Each
  file type in the summary has a "view files" link, and each file name inside it links to
  `/osi/{id}?type=...&filename=...`: that type's files, filtered, sorted and 100 to a page,
  with a CSV of the whole view. On that view the status counts, file count and coverage are
  for the type alone, and the summary is not shown ([#577](https://github.com/kospex/kospex/issues/577)).

- **Breaking: `kospex sca -out` no longer replaces an existing file unless you add
  `-overwrite`.** This applies to a dependency file and to `-dependabot`. A script that
  reruns to the same filename now exits 2 until it passes `-overwrite`. `-out` may not
  be the input file.

- **Breaking: `krunner file-metadata` needs a scope.** Give a `REPO_ID`, `-all`, `-org
  ORG_KEY` or `-server SERVER`, as `krunner key-person` takes. With none it shows its
  help and does nothing: it used to rebuild every repo, which takes hours on a large
  estate. An org key or server given as the plain argument now gets a hint to use `-org`
  or `-server`. A repo that fails, or whose clone has moved, is reported and skipped, the
  run ends with how many were rebuilt, up to date and failed, and `-strict` exits non-zero
  if any failed.

### Fixed

- **`krunner file-metadata -force` now rebuilds.** The flag was never passed on, so a
  repo whose HEAD and panopticas and scc versions were unchanged printed "up to date" and
  was skipped. It also deleted the few rows stamped with the HEAD commit first, which the
  rebuild does not need. `-force` now rebuilds every repo in scope. Each repo now says why
  it was rebuilt, listing every reason that applies (`HEAD changed (a1b2c3d -> e4f5a6b);
  panopticas version changed (0.0.19 -> 0.0.24)`), or what matched when it was skipped.
  The same lines appear when `kgit` or `kospex` syncs a repo. The reason for a rebuild and
  for a skip are both in `kospex.log` (a skip was not logged), and `krunner.log` gets the
  scope, one line per repo and the totals, so an unattended run can be read afterwards. After upgrading
  panopticas a plain `krunner file-metadata` is enough, as it rebuilds a repo whose
  recorded version differs from the installed one.
- **A failed `kospex sca -dependabot` run no longer removes the previous `-out` file.**
  It was emptied as the run started and deleted on any error, including Ctrl-C.
  `sca -out` now writes to a temporary file and replaces `-out` only on success.

## 0.7.0 - 2026-12-10

No database migration. `pip install -U kospex` is all that is needed, but kweb now
asks for a login: see Security below.

### Security

- **Breaking: kweb requires a login, and refuses unauthenticated requests.** Enter the
  passphrase set in `KOSPEX_WEB_PASSPHRASE`, or the one kweb prints when it starts.
  Scripts that call kweb without credentials stop working: set `KOSPEX_API_TOKEN` and
  send it as a bearer token (`/api/` only). Only `/login`, `/health` and `/static/` are
  open. Methods other than `GET`, `HEAD` and `OPTIONS` also need a matching `Origin`
  header unless they carry a valid token on `/api/`. Sessions last 8 hours and end
  when kweb restarts. This does not make kweb safe to expose on a network. See
  [Web UI authentication](https://docs.kospex.io/kweb/authentication).

- **`/clear-cache` is now a `POST`.** It empties kweb's request cache, so a `GET` is
  refused (CWE-650). As a write it needs a login and a matching `Origin`.

### Added

- **Author domain page** (`/meta/author-domains/<domain>`): every author address at an
  email domain with commits, repos and last commit, each linking to the developer page.
  Domains on `/meta/author-domains` link to it, keeping `?days=`.
- **Usage column** on the developer page's Technology View (`/developers/?author_email=`,
  `/developer/<base64>`): Active, Aging, Stale or Dormant per technology, from days since
  the developer's last commit in it, with the `/summary/` colours. Searchable in the table.

- **Package page** (`/dependencies/package/...`) lists every repository and file using
  one package, with the versions in use, how each version is known, and a CSV download.
  Package names on `/dependencies/` link to it. A package not found for an ecosystem
  offers a search of every ecosystem, and `?name=` alone lists the ecosystems that have it.
  "Where it is used" names the package and ecosystem and, from a repository or organisation,
  links to the wider usage.
- **Package summary** (`/dependencies/summary/...`) shows how many packages an estate,
  organisation or repository consumes per ecosystem (direct, only transitive, and not
  stated) and the 20 most used in each by repositories or versions. `/dependencies/` links
  to it.
- **Package list** (`/dependencies/summary/...?ecosystem=npm`) lists every package of one
  ecosystem, 100 to a page, sortable, filterable by name, with a CSV of the whole filtered
  list. Each ecosystem in the summary links to it.
- **Package search** (`/dependencies/search/...?q=`) finds packages by part of a name across
  ecosystems, within a scope, each linking to its package page.
- The dependencies page for one file shows the date of its last commit, with the author
  and committer email.
- The repository page and its dependencies page warn when the repository's last sync is
  more than 2 days old (the same period as the dependency check warning), with the
  command to refresh it.

- **`kweb2.use_external_auth()`** lets an application that mounts kweb handle
  authentication itself.

### Changed

- The login page says "Single User, Localhost Only Mode" under the heading.
- **Table rows are shorter** on the developers, repositories, dependencies, package,
  package summary, package list, package search and `/osi/` pages: about 36px a row
  instead of 56px, so more rows fit on a screen. The row height now comes from one
  shared definition (`src/templates/_table_cells.html`). Other pages are unchanged.
- `/osi/`: the ecosystem in the Dependency File Summary links to that ecosystem's package
  list (`/dependencies/summary/?ecosystem=maven`), for the same repository, organisation or
  server.
- `/meta/author-domains` loads in about 0.2s instead of 3.5s on a 1.5M-commit DB: all
  time now reads `developer_stats` rather than every commit. A `?days=` window still
  reads commits.

- **Logging in returns you to the page you asked for.** Opening a link while logged out
  sends you to `/login?next=...` and back to that page afterwards. Only a path on the same
  kweb is accepted (CWE-601, CWE-113); anything else lands on the home page, and a refused
  value is logged as a warning, escaped and truncated (CWE-117).
- **`kospex.auth.env` is created in your kospex home** on the next run of a command
  such as `kospex`, `kgit` or `kweb`, with every line commented out.
- **The web tests and `tests/manual/web_crawl.py` log in**, and the tests fail if a
  running kweb refuses them.
- **`/osi/` Dependency File Summary groups files by type** (for example every `*.csproj`
  on one row), showing the ecosystem and whether kospex parses it. Expand a row for the
  file names.
- **`/osi/` coverage warning is shorter.** It now says "N files not analysed" with
  "explain why" beside it, which shows the explanation and the most common file names.
  "N supported files not yet scanned" is its own line, with "show how" revealing the
  commands to run.
- **`/dependencies/` warnings match `/osi/`.** "N files not analysed" has "explain why"
  beside it, and a stale "Last checked" has "show how to fix" with the `krunner osi` and
  `kospex sca -save` commands, for the file when the page is narrowed to one.

### Fixed

- **kweb's key person page says why it has no list** for a repo whose only commits are
  merges, instead of showing nothing at the top 5 or 10. The commit history page's link
  to it now reads "Key Person".

## 0.6.2 - 2026-12-04

### Changed

- **kweb's key person page** (`/key-person/{repo_id}`) marks each author as top all
  time, top active (last 90 days) or both, and shows the top 5, 10 or all. It has the
  same breadcrumb as the Developers page, the date columns are last, and the Commit
  Summary section is gone. It also shows the all-time and active (90 days) bus
  factor at 50%, as `krunner bus-factor` calculates it, bots excluded.
- **kweb's repo page links to the key person page**, after Commit and Tenure statistics.

## 0.6.1 - 2026-12-01

No database migration.

### Added

- **`kgit gitlab --groups --tree`** indents each group under its parent.
- **Gradle lockfiles are read** by `kospex sca` and `krunner osi`: `gradle.lockfile`,
  `buildscript-gradle.lockfile` and `settings-gradle.lockfile`, with the exact version of
  every module Gradle resolved, transitive ones included. `is_dev` is false for a module on
  a production runtime classpath, true for one only on known test, tool or compile-only
  configurations, and unknown otherwise or when the file doesn't lock every production
  runtime classpath. In `buildscript-gradle.lockfile` and `settings-gradle.lockfile` every
  module is instead `is_dev` true, whatever its configuration, as they lock the build's
  own classpath. Every row is transitive, so `kospex sca` needs
  `-scope all` to show them. `krunner osi` won't find `settings-gradle.lockfile` until
  panopticas tags it (#507).

### Changed

- **`kgit gitlab --groups` shows each group's `parent_id`**, blank for a top-level group.

### Fixed

- **`kospex advisory-history` counted one vulnerability once per database ID** (#524).
  OSV files a vulnerability under each database's ID, so a GHSA record and its PYSEC twin
  were two advisories: requests 2.31.0 showed 6 where `sca -package ... -osv` shows 3.
  Records that share an ID or alias are now one, in the Advisories column and in `-json`
  (`advisory_count`, and `advisory_ids` with one ID per vulnerability). PyPI and Go
  counts drop; the share of releases with an advisory, the next clean release and the
  worst severity do not change.

## 0.6.0 - 2026-11-30

No database migration: `pip install -U kospex` is all that is needed.

### Added

- **`kgit integrity`** checks that each clone still follows its remote's default branch,
  and that the database has every commit in the clone, including commits a normal sync
  would skip. It also says when history was rewritten and kospex still holds the dropped
  commits. It reports with commands to fix, changes nothing, and exits 1 when a pull
  isn't enough. See [kgit](https://docs.kospex.io/kgit#integrity), which says what to do
  about each finding.
- **Experimental `kgit gitlab`** lists GitLab groups and projects, on gitlab.com or a
  self-managed server, and writes a clone list for `kgit clone -filename`. It needs
  `GITLAB_TOKEN` with the `read_api` scope. See [kgit](https://docs.kospex.io/kgit#gitlab).
- **`kospex db`**: `status`, `backup` (verified single-file backups, safe while kospex is
  running, with `-list` and `-prune`) and `journal-mode`. See
  [The kospex database](https://docs.kospex.io/database).

### Changed

- **kweb's hotspots page is clearer.** Complexity reads "not rated" for files such as
  Markdown and JSON instead of 0, and "not counted" replaces `None` for lines. Deleted
  files, including the old names of renamed ones, are hidden until you ask for them. The
  page has breadcrumbs, a **Code** column (lines without comments and blanks) beside
  Lines, and says what its figures cover.
- **New databases use SQLite's WAL mode**, so reading no longer blocks writing. Existing
  databases keep their mode until you run `kospex db journal-mode wal -apply`. Copying
  `kospex.db` is not a backup in WAL mode: use `kospex db backup`.
- **kweb `/developers/` shows status circles above the list**, most recently seen first.
  With more than 250 active developers it shows the busiest orgs (repos within an org)
  instead of a list. Lists over 250 rows are paged and sorted on the server.
- **Scopes are in the path** (`/developers/github.com~acme`); `?org_key=` and `?repo_id=`
  still work, and an unknown one is now a 404.
- The developers page has a line of totals in place of the two cards, and clickable status
  circles like the summary's, which names "Unmaintained" developers **Dormant**.
- **Search developers by part of their email** (`?q=`). The search covers the page's scope,
  which the search box names, with a link to search all repositories.
- The Active list counts commits and repos for all time. The old "active developers (last
  90 days)" link counted only commits in those 90 days; `?days=90` still does.
- **The developer circles on the summary page (and `/`) are links** to that status's list,
  in the same repo, org or server. The "Total" above them now keeps that scope too.
- A summary for a server, org or repo has a breadcrumb saying so.
- **kweb `/repos/` shows status circles above the list**, scoped by the path
  (`/repos/github.com~acme`). Each opens that status's repositories (`?status=`), which
  `/repos/` ignored before; an unknown status is now a 400.
- **The repository circles on the summary page (and `/`) are links** to those lists, in
  the same server or org, and the repository "Total" keeps that scope.
- On `/repos/`, a one-line developer count, linking to each developer list, replaces the
  "Developer Status" and "Repo Maintenance Status" tables. Server and org pages have a
  breadcrumb. With a status open, the line counts the developers of the listed repos,
  by their latest commit in any repository on the page's server or org.
- **`/repos/` has a Present column**: the repository's authors who committed to any synced
  repository in the last 365 days, by the `/orphans/` rules. A number lists them with
  each one's status, under the repository's own; otherwise it reads Orphaned or No authors.
- `/orphans/` calls its "Active" column **Recent**. The CLI and CSV are unchanged.
- Repository names on the all-repositories and server pages are `org/repo`.
- **A repository in `/repos/` (`/repos/{repo_id}` or `?repo_id=`) redirects to its
  `/repo/` page.** It listed every repository before.
- A repository whose developer stats are missing or out of date no longer makes `/repos/`
  read all commits; only that repository is read from them.
- **The developer view lists technology by language**, as the repo view does, instead of
  by file extension. Each path in the developer's history is named, so files since
  deleted or moved are still counted; paths that can't be named show as `Unknown`.
  "# Commits" now counts commits rather than file changes, and "# Files" is new.
  The `/api` routes and `kospex author-tech` are unchanged.
  The two views can still differ for a file: scripts named only by a shebang line show as
  `Unknown` on the developer view, and the repo view shows languages as stored until
  `krunner file-metadata -force` is run.

- **The developer view's header is rearranged.** It is headed by the user name with the
  full email beneath, and the technology radar sits beside it, showing up to eight
  named languages (hidden below three). The GitHub link now appears only for a person's
  `users.noreply.github.com` address; before, any address was linked as if the part
  before the `@` were a GitHub account.

- **`kgit clone -filename` carries on past a failing repository.** It lists failed and
  refused repositories at the end, skips blank lines, and exits 1 if any failed (it
  exited 0 before).

- **kweb `/repos/` loads faster on large estates.** Commits, authors, last commit,
  developer statuses and active developers are read from `developer_stats`. Committers are
  still counted from commits. While any repository's stats are missing or out of date
  (`kospex system-status` shows this) the page reads commits as before.

### Fixed

- Developer stats and org sync listings take the write lock before reading, so in WAL
  mode another writer can no longer make them fail with `database is locked`.
- `/developers/` ignored a server scope and listed every developer.
- `/developers/active/{repo_id}` listed nobody.
- The active developer count on `/repos/` compared commit timestamps as text, so timezone
  offsets could miscount commits near the 90-day cutoff. This is fixed on `/repos/` when it
  reads `developer_stats`, not yet on other pages that count active developers.

- **One filename or author name that isn't UTF-8 no longer fails a whole
  repository** (#479). git prints such bytes as they are, and kospex decoded
  its output strictly, so a single path anywhere in the history, even a file
  deleted years ago, made `krunner file-metadata` raise `UnicodeDecodeError`
  and rebuild nothing for that repository. Seen on androidx/androidx after 16
  minutes. Commit sync, `scc`, the author queries, `kgit pull` (with
  `core.quotePath=false`) and the background agent's pull decoded the same
  way. Each invalid byte is now replaced with U+FFFD, which is how
  `commit_files` already stores such a path, so the paths still match. On an
  existing database, run `krunner file-metadata -force REPO_ID` for a
  repository that failed, then `krunner osi REPO_ID`. Output is now decoded
  as UTF-8 whatever the locale: on a machine with a non-UTF-8 locale, a
  re-sync stores non-ASCII names correctly where earlier syncs garbled them.

- **`krunner todo` records TODOs in files that aren't UTF-8** (#478). It
  failed for the whole repository on one Latin-1 line containing a TODO. On
  Linux with a UTF-8 locale it didn't fail: GNU grep called such a file binary
  and its TODOs were left out without a message. grep now runs with
  `LC_ALL=C`, so those lines are recorded, with each invalid byte as U+FFFD.
  Files with NUL bytes are still skipped as binary.

### Removed

- **`kospex hotspot`**, which failed with an error on most repositories and wrote to the
  database without being asked. Use kweb's `/hotspots/{repo_id}` page. No data is lost.
  (#518)


## 0.5.2 - 2026-11-25

No database migration: `pip install -U kospex` is all that is needed.

### Added

- **`kospex sca -dependabot FILE -out OUT -next-clean`** adds the first release above each
  alert's `current_version` that OSV lists no advisory for: `sca_next_clean_version`,
  `_age_days`, `_affected_between` and `_status`. Off by default: without the flag the
  output is unchanged and nothing is sent to `api.osv.dev`. It works per package, never
  changes `sca_status`, and stops asking OSV after three failed batches in a row.

- **`kospex advisory-history -package TYPE:NAME[@VERSION]`** is back. It lists a
  package's recent stable releases (`-limit`, default 20; `-pre` adds pre-releases)
  with their OSV advisories, says what share of all stable releases have a known
  advisory, overall and per major version, and names the next release after the
  start with none. Releases are ordered by version number, not publish date, and one
  that OSV could not answer for shows `?`, never 0. `-all` lists every release, newer and older than the start. `-upgrade` (with `@VERSION`) lists the
  releases from that version up to the next release with no known advisories. `-json` prints the same
  result.
  The old `-ecosystem E -package NAME` form still works. It replaces the version that
  crashed with `IndexError` on scoped npm, Maven and Go packages and was disabled in
  0.2.0. OSV is asked once per 1000 releases, not once per release.
- **Developers page breadcrumb.** `/developers/` scoped by `?repo_id=` or `?org_key=`
  now shows the server / org / repo breadcrumb and a scope label under the heading.
  The unscoped page is unchanged. The page also says which window it shows ("All time"
  or "Active (last N days)", from `?days=`), the active view links back to "Show all
  time" in the same scope, and a `days` that is not a whole number of 1 or more is now a
  400 rather than a 500.
- **Committers view.** `/developers/?view=committers` lists committers (the people who
  applied a commit, often not its author: 26,504 committers against 79,929 authors in
  one 5000-repo estate), keeping `repo_id` / `org_key` and the `days` window. The
  Committers card's View More goes there, and the card for the view being shown reads
  "Shown below" instead of linking to itself. Committer rows link to
  `/commits/?committer_email=`. Bot identities, as detected by the same
  `EmailAnalyzer` that `krunner key-person` uses, carry a "bot" label, and both CSV
  downloads gain `is_bot` and `bot_type` columns. A repo-scoped page also links to
  Author / Committer collaborators. The collaboration table
  (`/collab/{repo_id}`) labels bot authors and committers the same way, and its
  committer links now reach `/commits/` in that repository instead of a Developers
  URL that ignored them. An unknown `view` is a 400.
- **Repo page quick links.** A Developers link (scoped to the repository) sits before
  "Explore the graph", and a "What do these options do?" show / hide link under the
  list describes each one.
- **Collaboration breadcrumbs.** `/collab/{repo_id}` shows the server / org / repo /
  Collaboration breadcrumb, and `/collab/graph/{repo_id}` shows the server / org /
  repo / Collaboration / Network graph breadcrumb in place of the raw `Repository:
  <repo_id>` line.

## 0.5.1 - 2026-11-25

No database migration: `pip install -U kospex` is all that is needed.

### Added

- **Landscape page scoping.** `/landscape/` with `?repo_id=` or `?org_key=` now has
  the server / org / repo breadcrumb and scope label, and its technology links stay in
  that scope. `/tech/{tech}` accepts `?org_key=` (the repository list, the "do not
  have" view and its counts), and the Organisation page's Tech links use it. A
  Top 5 / 10 / 20 / All selector, above the chart and in the Technology Breakdown,
  limits both chart and table. The chart has a fixed height, and the Download link
  no longer renders `/landscape/None` for a `?repo_id=` scope. `/tag/{tag}` also
  accepts `?org_key=`, and `/developers/` accepts `?repo_id=` / `?org_key=` with
  scoped Download and related links.

- **`kospex sca -package TYPE:NAME@VERSION -osv`** adds OSV's advisories for that
  version after deps.dev's: the fixed version, the worst severity with where it came
  from, withdrawn advisories marked, and a comparison of what each source lists. It
  needs the `@VERSION`, and an OSV failure leaves deps.dev's output and the exit code
  alone. Records OSV files under several IDs are shown once. CVSS v3 vectors are scored
  by kospex (`kospex.scoring.cvss`); a CVSS v4-only advisory shows the database's label
  or `UNSCORED`. Only the package name, ecosystem and version are sent, and never for a
  name in `KOSPEX_DEPS_PRIVATE`.

## 0.5.0 - 2026-11-22

Database migrations `0014` and `0015`: back up `~/kospex/kospex.db`, then run
`kospex upgrade-db -apply`. `kgit sync --org` / `--user` can't save a listing
until `0014` is applied. `0015` adds a small index on merge commits; without
it, `kospex orphans` and `/orphans/` work but read every commit.

### Added

- **`kgit sync --org` records each repository's visibility: `public`,
  `private` or `internal`**, as GitHub reports it, in
  `org_sync_items.visibility`. Each listing counts internal repositories in
  `org_sync_listings.internal`. `-inventory` and `-status` print a
  `public / private / internal` line, and `-history` has an `internal` column.

### Fixed

- **`kreaper delete-repo -dry-run` ignored `-table`** (#472). It listed every
  table, `repos` included, while `-table TABLE -yes` deletes from that table
  only. It now counts just that table, and an unknown table name is reported
  before the dry run. `docs/refreshing-data.md` adds the re-sync this enables:
  `-table commits`, then `kgit pull REPO_ID`, which keeps the `repos` row.
- **Internal repositories looked public.** On an organisation owned by a GitHub
  Enterprise account, internal repositories (readable across the enterprise,
  not by the public) were recorded only as `private = 0`, the same as public
  ones. `private` keeps its meaning, so existing rows stay correct.
  Repositories listed before `0014` have no recorded visibility. For an
  unfinished run, `kgit sync --org OWNER -inventory -refresh` fills it in
  without cloning.
- **`KOSPEX_DB` and `KOSPEX_CONFIG` now take effect** (#466). Every command
  replaced them with their defaults at startup, so
  `KOSPEX_DB=/path/to/copy.db kospex upgrade-db -apply` migrated
  `~/kospex/kospex.db`, not the copy. A custom `KOSPEX_CONFIG` file was never
  read.
- **`KOSPEX_DB` in `kospex.env` now takes effect.** It was ignored.
- **A leading `~` is expanded in `kospex.env` paths and in `KOSPEX_HOME`.**
  `KOSPEX_CODE=~/code` in `kospex.env` was reported as missing, and
  `KOSPEX_HOME=~/khome` in the environment created a `./~/khome` directory
  in the current directory.
- **The "KOSPEX_CODE directory does not exist" warning names the path it
  checked**, not always `~/code`.
- **Logs are written to `KOSPEX_LOGS` when it is set.** They always went to
  `$KOSPEX_HOME/logs`.
- **`KOSPEX_LOG_LEVEL`, `KOSPEX_LOG_RETENTION_DAYS` and `KOSPEX_CONSOLE_LOGGING`
  work from `kospex.env`.** They were ignored there by every command, because
  logging is set up before `kospex.env` is loaded. The environment still wins
  over `kospex.env`, and `~/kospex/config.json` over both.

### Changed

- **`kospex orphans` is no longer experimental, and orphaned now means "no
  one who authored this code is still here".** A repo's authors are everyone
  who authored a commit to it, all time (`-window DAYS` limits that), with
  merge commits and bots excluded; it is Orphaned when none of them has
  committed in the last year (`-here-days`, default 365, the threshold
  research that tested it chose for "has left"). An `Active` column counts
  the authors who committed in the last 90 days (`-days`). It used to count only the last 365 days, by
  committer email against an author-email active list, so a GitHub web merge
  (committer `noreply@github.com`) always looked like someone who had left,
  and a repo with no recent commits was reported Orphaned whoever wrote it.
  Bots now have their own `Bots active` column, a repo with no human author is
  `No authors`, and a `-target-list` repo not in the DB is `Not synced`. The
  output is one status line per repo and a rich table, without the author
  table it printed first. New columns: `Last commit`, and `Last sync` (days
  since each repo was last fetched or synced, in red past the new
  `-stale-days`, default 30, with the `kgit pull` command that syncs them).
  The `-csv` columns changed; see `docs/kospex.md`.
- **`kospex orphans -active-in estate|server|org`.** Where a person counts
  as still here: any synced repo (the default), the repo's git server, or its
  kospex org (`server~owner`, so GitLab nested groups and self-hosted servers
  work too).
- **kweb `/orphans/` uses the same rule as the CLI.** It counted only the
  last 365 days by committer date, counted bots and merges as authorship, and
  showed repos with no recent commits as orphaned. It now shows the same
  statuses, bots, last commit and last sync, with a menu
  for the `active_in` scope and an "explain column headings and table"
  toggle.
- **Every path setting follows one order: environment, then `kospex.env`,
  then the default.** That covers `KOSPEX_DB`, `KOSPEX_CODE` and `KOSPEX_LOGS`,
  and the less common `KOSPEX_KRUNNER`, `KOSPEX_STAGING` and `KOSPEX_ASSESSMENTS`.
  `KOSPEX_HOME` and `KOSPEX_CONFIG` are read from the environment only, since
  they locate `kospex.env`. If the file sets either one, it is ignored and
  `kospex init --verbose` warns.
- **`kospex init --validate` and `kospex system-status` show where each path
  came from**: `(environment)`, `(kospex.env)` or `(default)`.
- **`kospex.env` is read by one parser**, so an `export ` prefix or an inline
  comment is handled the same everywhere.
- **New page: [Configuration](https://docs.kospex.io/configuration).** It covers
  where kospex keeps its files, which value wins, the `kospex.env` format, and
  the preference, credential and logging settings.

## 0.4.2 - 2026-11-20

No database migration. Nothing new is stored.

### Added

- **How far behind the latest release, by major / minor / patch.** Counted
  along the upgrade path: every minor and major step, plus the patches on the
  newest minor line of each major. Fixes published to older lines are left
  out, because an upgrade never installs them: react 16.12.0 to 19.3.1 is
  3 major, 8 minor and 4 patch releases, of 44 in between.
  - **`krunner osi`** adds nine columns at the end of its CSV:
    `latest_version`, `behind_level` (`major`, `minor`, `patch`, `none` or
    `ahead`), `behind_major`, `behind_minor`, `behind_patch`, `behind_other`
    (a fourth-component step, as in NuGet), `behind_releases` (every release
    in between), `behind_on_major` and `latest_on_major` (newer releases on
    the major in use, and the highest). They are empty when a package was not
    looked up or is on a pre-release. They are not saved to the database.
  - **`kospex sca FILE`** adds `latest` and `behind (M/m/p)` columns, e.g.
    `major (3/8/4)`. `-out` and `-json` have them as `latest_version` and
    `behind`.
  - **`kospex sca -package TYPE:NAME@VERSION`** shows the upgrade path to the
    latest release and, when that is a major away, the newest release on the
    major in use. "N releases behind" now reads "N releases were published
    between VERSION and the latest", since it counts fixes to older lines.
- **`kospex.dependencies.version_diff`**, for comparing two versions offline:
  the raw per-component difference (`version_diff`) and the level of the
  change (`change_level`).

`versions_behind` is unchanged. It counts by publish date, so it can differ
from `behind_releases`, which counts by version: react 16.12.0 reads 43 and
44.

## 0.4.1 - 2026-11-18

No database migration. Run `krunner osi` to refresh `versions_behind` (see
Fixed). If `REQUESTS_CA_BUNDLE` points at `~/kospex/REQUEST_CA_CERTS`, run
`kospex connectivity -save` to replace it.

### Added

- **`kospex sca -package TYPE:NAME@VERSION` looks up one version.** It is
  placed in the Releases table between the first and latest releases (or
  marks them, if it is one of them), with how many releases it is behind the
  latest and a table of its known advisories: ID, CVE, CVSS 3 score and
  title. deps.dev lists one vulnerability under several IDs, such as a GHSA
  and a PYSEC; aliases are shown as one row. An advisory with no CVSS 3 score
  shows `-`, not deps.dev's `0`, since it may be scored under CVSS 4 only.

### Changed

- **`kospex sca -package` shows the latest release as well as the first.**
  The table is now titled `Releases`, with an Age column (`2y 4m`, `33d`).
  Latest is deps.dev's default version, or the highest release when that is
  a pre-release, the same rule `versions_behind` counts from. The `First (any)`
  and `Latest (any)` rows include pre-releases, and only appear when that
  gives a different answer, such as react's daily builds or a release
  candidate newer than the latest release. A summary line counts versions,
  pre-releases, deprecated versions and releases in the last 12 months, and a
  deprecated latest release is flagged with deps.dev's reason. `-package` now
  always fetches from deps.dev instead of the URL cache, so a release from the
  last day is not missed.

### Fixed

- **`versions_behind` counts from the highest release, not the most recently
  published one, when deps.dev's default version is a pre-release.** A
  backport published after the newer line's release became the starting
  point: netty-handler (default `5.0.0.Alpha2`) counted from 4.1.140 rather
  than 4.2.20, and litellm (default a `.dev` build) from 1.103.5 rather than
  1.105.1. Maven and RubyGems versions are now ordered numerically (4.10
  above 4.9) instead of as strings. Stored values change on the next
  `krunner osi`. On a 24,740-version development database, 3 rows moved,
  each down by one.
- **`kospex sca -package` no longer reports a failed connection as "deps.dev
  has no record".** An SSL certificate error now says so and explains how to
  set `REQUESTS_CA_BUNDLE`, which is needed behind a TLS-intercepting proxy
  because requests ignores the system certificate store and `SSL_CERT_FILE`.
  Other connection errors and unexpected HTTP statuses are reported as such;
  only a 404 is "no record". Failed requests to external URLs are now logged
  in `kospex_query.log`. The troubleshooting page has a new section on SSL
  certificate errors.
- **`kospex sca FILE` and `krunner osi` say why lookups failed.** When
  requests to deps.dev or PyPI get no response, the rows were already recorded
  as `lookup_error`, but nothing said why. The run now ends with the number of
  failed requests by error type, and for SSL errors the `REQUESTS_CA_BUNDLE`
  advice. The summary is also logged at WARNING in `kospex.log` (sca) or
  `krunner.log` (osi), for scheduled runs whose output nobody sees.
- **A `REQUESTS_CA_BUNDLE` (or `CURL_CA_BUNDLE`) path that doesn't exist no
  longer ends `kospex sca` or `krunner osi` with a traceback.** They stop
  before looking anything up and name the variable and path. A leading `~` in
  `~/kospex/kospex.env` is now expanded.
- **`kospex connectivity` finds a CA bundle that works, and `-save` saves
  it.** `-save` used to write the certificate api.deps.dev presented to
  `~/kospex/REQUEST_CA_CERTS` and suggest it as `REQUESTS_CA_BUNDLE`, which
  can't verify anything. When verification fails, connectivity now checks the
  system CA bundles and names the one that verifies api.deps.dev. `-save`
  writes it to `~/kospex/kospex.env`, and warns if a `REQUESTS_CA_BUNDLE` set
  in the shell would still take precedence. The certificate's subject and
  issuer, which never printed, now do. If you set `REQUESTS_CA_BUNDLE` to
  `REQUEST_CA_CERTS`, run `kospex connectivity -save` to replace it.

## 0.4.0 - 2026-11-17

**Database migration `0013`.** After upgrading:

1. Back up `~/kospex/kospex.db`, then run `kospex upgrade-db -apply`.
2. Run `krunner file-metadata` if the database was synced with panopticas
   older than 0.0.24, so Gradle settings files and scripts are tagged.
3. Run `krunner osi` to read them.

**Scripts that pass `kgit sync ... -relist` need changing to `-restart`.**
There is no alias (see Changed).

### Added

- **`kgit sync --org` / `--user` can sync only active repositories.**
  `-active` syncs the repositories pushed to in the last 90 days, or
  `-active N` in the last N days, from the saved listing. The rest stay
  `pending` for a later run with a wider window or none, so one inventory can
  be synced in stages. `-status -active N` shows the split without syncing.
  Put the owner before `-active`: the number is optional, so
  `--org -active acme` reads `acme` as the days.
- **`-refresh`** lists the owner again and merges it into the unfinished run,
  keeping each repository's progress. `-active` does this by itself when the
  run's listing is older than `KOSPEX_ORG_SYNC_REFRESH_DAYS` (default 2; `0`
  lists every time). A plain resume still never lists again.
- **A `gone` status** for a repository that a refreshed listing no longer has.
  Its previous status is kept in the detail (`was synced`). Migration `0013`
  adds `org_sync_runs.listed_at`, the time of the run's latest listing.
- **A history of listings.** Every saved listing, first or refresh, is
  recorded in `org_sync_listings` with what changed since the one before:
  new, gone, back, renamed, newly archived and unarchived.
  `kgit sync --org acme -history` shows them, from the DB only. Each item
  also records `first_listed_at`, `archived_seen_at` and GitHub's
  `created_at`, so weekly listings show which repositories were added or
  archived, whether or not they were synced. Existing runs are backfilled.
- **Each `kgit sync --org` / `--user` command is recorded** in
  `org_sync_commands`: its options as typed, what it listed and synced, and
  the GitHub token it used (login, kind, source variable and expiry, never the
  token). A run done over several commands with different options, or a
  listing that shrank after a change of token, can be traced.
- **`kgit sync --org` / `--user` logs what it did to `kgit.log`** (#443): the
  command and token identity (never the token), each listing, each repository
  (skipped and failed as warnings, with the reason), an interruption with its
  resume command, a stop or error, and the totals. Every line starts
  `kgit sync github.com~acme:`, so one owner's runs can be grepped out.
- **`kgit pull --stale DAYS`** pulls only the repos not refreshed in DAYS
  days: last fetched, or last synced if kgit never fetched them. With `--check`
  it shows only those.
- **Gradle settings files and every other Gradle script are read** (#436),
  with the same reader as `build.gradle(.kts)`.
  - Settings files: the top-level `plugins { }` block (settings plugins such
    as foojay-resolver and develocity, by id and version) and `buildscript`
    classpath. `pluginManagement { plugins { } }` only sets default versions
    and is not read.
  - Every other script: build files renamed by a settings file (such as
    firebase-android-sdk's per-library `*.gradle.kts`), script plugins,
    precompiled convention plugins in `buildSrc` or `build-logic`, and
    committed init scripts. A script's rows belong to that script, not to each
    module that applies it.

  On a 403-repository development estate this adds about 1,060 dependency
  rows from 95 files, 982 of them firebase-android-sdk's. 115 scripts declare
  none and report `empty`. 15 report `parse_error`: they declare dependencies
  only in forms kospex doesn't read, such as `libs.findLibrary(...)` helpers
  or a computed jar path. No `build.gradle(.kts)` file's rows change. Rows
  appear when `krunner osi` next reads each repository.
- `pylock.toml` and NuGet's per-project `packages.<project>.lock.json` are
  recognised through panopticas' `is_pylock()` and `is_nuget_project_lock()`
  instead of copies of their patterns. Neither has a parser yet.
- **Package names that are never looked up.** `KOSPEX_DEPS_PRIVATE`, in the
  environment or `~/kospex/kospex.env`, lists name prefixes as
  `ecosystem:prefix` (`maven:com.example,go:github.com/example`). A matching
  package is never sent to deps.dev or PyPI by `kospex sca`, `krunner osi`
  or the Maven BOM fetch, whatever `-enrich` or `KOSPEX_DEPS_ENRICH` say. Its rows are saved with the new resolution
  `private_skipped` and shown as **Private**. A prefix matches at a `.`/`:`
  (Maven) or `/` (Go) boundary, ignoring case. `maven:` covers Gradle, and
  `GOPRIVATE` is honoured for Go. Only `maven` and `go` are supported; any
  other ecosystem, or a malformed entry, is an error. `krunner osi` reports the
  prefixes before it starts and warns about current rows that match one but
  were looked up before. `kospex sca` says how many packages were private, and
  `-package` refuses a private name. The `kospex init` config template lists
  the setting, commented out.

### Changed

- **`kgit sync`: `-relist` is now `-restart`.** It closes the unfinished run
  and starts again from a fresh listing, as before. `-relist` is removed with
  no alias, so a script that passes it fails with `No such option '-r'`.
- **`kgit sync`'s suggestions repeat every option.** `Continue with`,
  `Resume with` and the other suggested commands now carry `-ssh`,
  `-no-prompt`, `-skip-archived` and the fork options as well as `-active`,
  `-next` and `-no-auth`, in a fixed order, so a copied suggestion does what
  was asked. `-no-auth` now comes after `-next`.
- **`kgit pull --check` ages a repo by its last refresh**: `last_fetch`, or
  `last_sync` for a repo kgit never fetched. Those repos used to sort first as
  `never` however recently they were synced.
- **Gradle settings files and every other Gradle script are recognised.**
  panopticas 0.0.24 tags every `*.gradle` and `*.gradle.kts` file as a
  dependency file, settings files included. kospex only knew
  `build.gradle(.kts)`, so after a re-sync the rest would have shown on
  `/osi/` and `/dependencies/` as unrecognised files.
  - `settings.gradle` and `settings.gradle.kts` have their own entry.
  - Every other Gradle script is recognised through panopticas'
    `is_gradle_script()`: build files renamed by a settings file (such as
    `firebase-ai.gradle.kts`), script plugins, precompiled script plugins and
    committed init scripts.
  - Both are read with the build-file reader (see Added above).
    `build.gradle(.kts)` is read as before.

  kospex now requires `panopticas>=0.0.24` (was `>=0.0.23`), because
  `is_gradle_script()` is first exported in 0.0.24. Run `krunner
  file-metadata` on an existing database to tag files synced with an older
  panopticas.

### Removed

- **The `/recent/` kweb page.** It was a stub that always showed an empty
  table. `kgit pull --check --all` lists when each repo was last fetched and
  synced.

### Security

- **kweb no longer runs on a Starlette with known advisories.** Every FastAPI
  version kospex allows accepts Starlette 0.46.0, so an environment that
  already had an old Starlette kept it. Starlette is now listed directly as
  `>=1.3.1`, the first release with no published advisories: upgrading kospex
  now upgrades Starlette too. The advisories cleared include
  `request.form()` size limits ignored for URL-encoded forms
  (GHSA-82w8-qh3p-5jfq), `Host` header and request-path poisoning of
  `request.url` (GHSA-86qp-5c8j-p5mr, GHSA-jp82-jpqv-5vv3), multipart and
  `Range` header denial of service (GHSA-2c2j-9gv5-cj73, GHSA-7f5h-v6xp-fcq8),
  `HTTPEndpoint` method dispatch (GHSA-x746-7m8f-x49c) and UNC paths in
  `StaticFiles` on Windows (GHSA-wqp7-x3pw-xc5r).
- **Dependency floors raised:** click `>=8.4.2`, uvicorn `>=0.52.4`.
  python-dateutil is now capped at `<5`, and has been tested on 4.0.0.

## 0.3.1 - 2026-11-13

### Highlights

**No database migration.** Upgrading from 0.3.0 needs no `kospex upgrade-db`.
Stored dependency rows keep their old Maven and NuGet range, npm ceiling and
Guava `versions_behind` results until `krunner osi` (or `kospex sca -save`)
reads their repo again.

**Changes that scripts will notice:**

- `krunner key-person` needs exactly one scope (`REPO_ID`, `-all`, `-org` or
  `-server`), shows a table instead of always writing `key-people*.csv`, and
  has new, fixed CSV columns. Use `-out FILENAME` or `-stdout` for the CSV.
- In the CSV from `key-person` and `bus-factor`, a text value starting with
  `=`, `+`, `-` or `@` gets a leading `'`. `-raw` writes values as stored.

**New:**

- `-no-enrich`, or `KOSPEX_DEPS_ENRICH=false`, parses dependencies without
  contacting deps.dev or PyPI.
- `krunner bus-factor`, and a summary after the `krunner repo-size` table.

### Added

- **Parse dependencies without looking them up.** `kospex sca` and
  `krunner osi` (including `-next`) take `-no-enrich`, which extracts and
  saves the dependencies without contacting deps.dev or PyPI. Set
  `KOSPEX_DEPS_ENRICH=false` in the environment or `~/kospex/kospex.env` to
  make that the default; `-enrich` overrides it for one run. The rows are
  saved with the new resolution `not_checked` and no lookup data, and kweb
  shows them as **Not checked** rather than up to date, and lists them under
  *No check date recorded* as parsed with lookups off. A later run with
  lookups on replaces them. Rows already looked up at the same commit keep
  that lookup, and `krunner osi` reports how many current rows in its scope
  were looked up before it starts. `kospex sca -package` refuses while lookups are
  off, unless given `-enrich`. An unrecognised `KOSPEX_DEPS_ENRICH` value is
  an error. The `kospex init` config template lists the setting, commented
  out.
- **`krunner bus-factor`**: for each repo in scope, the fewest authors whose
  commits make up at least a given share of the repo's commits. It is calculated
  for all time and for the last `-days` (default 90). `-threshold` takes up to
  three percentages (default `50`, e.g. `-threshold 50,80`). Merge commits are
  not counted. The table shows the bus factor with bots excluded, next to the
  bots' share of commits. The CSV has both the bots-excluded and the
  all-authors bus factor for each threshold, with one row per repo.

### Changed

- **`krunner key-person` reworked, a breaking change.** It now needs exactly one
  scope (`REPO_ID`, `-all`, `-org ORG_KEY` or `-server SERVER`), as
  `kospex rebuild` does. Previously no argument meant every repo, and a server or
  org could be given positionally. It shows a table by default and no longer
  always writes `key-people*.csv`. `-out FILENAME` also writes the CSV (it will
  not replace an existing file without `-overwrite`), and `-stdout` writes only
  the CSV, to stdout, for another process to read. The CSV columns are new and
  fixed: `repo_id` comes first, numbers have no `%`, dates are ISO-8601 UTC, and
  `is_bot`, `rank` and the repo totals are included. New options are `-days` and
  `-all-authors`. Both `key-person` and `bus-factor` read one grouped query
  rather than copying the commits table into memory.
- **The CSV from `key-person` and `bus-factor` is spreadsheet-safe by default**
  (CSV formula injection, CWE-1236). Author emails are free text in git, so a
  text value starting with `=`, `+`, `-`, `@`, a tab or a carriage return gets a
  leading `'`, and a spreadsheet shows it rather than running it. `-raw` writes
  values exactly as stored, for a program that joins the CSV back to the kospex
  DB. It needs `-out` or `-stdout`.
- `KospexQuery.key_person(days=...)` now uses `days`; it was always 90. A repo
  whose only commits are merges no longer divides by zero.
- **`/osi/` has the server / org / repo breadcrumb** that the repo,
  dependencies and tenure pages already show, plus the scope label under the
  heading. On `/osi/github.com~square~retrofit` it reads
  `github.com / square / retrofit / Open Source Inventory`, each segment
  linking back to its own view. The all-repositories `/osi/` page has none.
- **`krunner repo-size` prints a summary after the table** (#420): the number
  of repos, the total size in GB and MB, and the median repo size in MB.
  The summary also shows the mean, P25 / P75 / P90, the largest repo, the
  share of the total held by the 10 largest repos and the share that is
  `.git` (#424). It then lists the 10 largest repos and the history-heavy
  ones: above P75 in size with a `.git` at least 10x the checkout. The table
  and the `-csv` output gain a `.git ratio` column (`.git` size ÷ checkout
  size). `-top N` sets how many of the largest repos are listed (default 10),
  and `-heavy-ratio X` sets the history-heavy threshold (default 10).

### Fixed

- **`versions_behind` no longer counts Guava twice** (#415). Guava publishes
  every release in two flavours, `33.8.0-jre` and `33.8.0-android`, and both
  were counted, so a project read about twice as far behind as it is
  (`32.1.3-jre`: 42, now 21). A Maven version ending in `-jre` or `-android`
  now counts only releases of the same flavour, and the default's own twin is
  never counted as behind. Versions without a flavour, such as `22.0` from
  before the split, are unchanged.
- **Maven and NuGet version ranges are looked up at a version** (#414).
  `clean_version_spec` read interval notation as if it were npm, so
  `[1.0,2.0)` was sent to deps.dev as `2.0)`, `(,2.0]` as `2.0]`, and `[1.0,)`
  and `[1.5]` unchanged. Each lookup missed and the row was recorded as
  `version_yanked`. Now `[1.5]` is looked up as `1.5`, and an inclusive lower
  bound such as `[1.0,2.0)` or `[1.0,)` at `1.0`. Any other interval (an
  exclusive lower bound, no lower bound, or a union) needs Maven's version
  ordering to evaluate. Those are recorded with the new resolution
  `range_not_evaluated` and nothing is looked up. So is an inclusive lower
  bound deps.dev doesn't list, because a range can't be yanked. Gradle
  declarations use the same notation.
- **An npm range with only a ceiling is no longer checked at that ceiling**
  (#414). `<4.0.0` contains one version, 4.0.0, which is the one the range
  excludes; when it was published, its advisories and versions behind were
  recorded for the row. The written version is now kept only if the range
  allows it, as for PyPI, and otherwise the lowest published version the
  range allows is used.

### Security

- **Reading a Maven, NuGet or Gradle version range no longer takes polynomial
  time** (CWE-1333). The interval pattern allowed optional whitespace on both
  sides of a part that could itself contain whitespace, so a failed match
  tried every way of splitting a run of spaces: 163 characters took 5 s, and
  each doubling took about 27 times longer. Declared versions come from the
  scanned repository's manifests. Intervals are now read with a linear scan,
  which gives the same result as the pattern for every string up to 6
  characters over the characters that matter.

## 0.3.0 - 2026-11-10

### Highlights

**Upgrading an existing database takes three commands, in this order.** Back
up `~/kospex/kospex.db` first:

```bash
kospex upgrade-db -apply
krunner file-metadata
krunner osi
```

- Migration `0012` adds the tables `kgit sync --org` records its runs in. A
  plain sync works without it; `kgit sync --org`, `kgit sync --user` and
  `kgit github -sync` need it.
- `krunner file-metadata` tags the files panopticas 0.0.22 and 0.0.23 newly
  recognise, such as Gradle version catalogs, so the `krunner osi` that follows
  reads them.
- Stored dependency rows keep their old `versions_behind`, `resolved_version`
  and status until `krunner osi` (or `kospex sca -save`) reads their repo
  again.
- If you ran `kospex rebuild developer-stats` on 0.2.0, run it again (#352).

kospex now requires `panopticas>=0.0.23`.

**Changes that scripts and alerts will notice:**

- `kospex deps -file` and `-dev` are removed; use `kospex sca FILE`. Passing
  either is a usage error (exit 2).
- `kgit github USER` lists only the repositories the user owns
  (`-include-member` lists the rest), and `kgit github OWNER -sync` now runs
  `kgit sync --org` / `--user`, which records forks but skips them.
- Every kospex pull is fast-forward only. A clone whose remote history was
  rewritten is no longer pulled or synced.
- kweb returns 404 for a repository, organisation or server id that isn't in
  the database, instead of an empty page with HTTP 200.
- `kospex sca` gains the columns `checked at` and `resolution`, and `-json` /
  `-out` gain `resolved_version` and `resolution`. `kospex sca -save` only
  saves from the checkout kospex synced.

**New:**

- More dependency files are read: Gradle version catalogs and build files,
  `pom.xml` (including versions an imported BOM sets) and `yarn.lock`.
- `kgit sync --org` and `kgit sync --user` sync a whole GitHub organisation or
  user, and can be stopped and resumed.
- `versions_behind` counts releases, not pre-releases, and npm and PyPI ranges
  are looked up at a version they allow instead of being reported as yanked.

### Added

- **Gradle version catalogs (`gradle/libs.versions.toml`) are now read** (#229).
  Each library and plugin in the catalog becomes a dependency row, looked up on
  deps.dev for advisories and versions behind, including packages from Google's
  Maven repository such as `androidx.*`. Rows have a new `package_use`,
  `version-catalog` (`kospex sca -scope version-catalog`): the catalog sets the
  version a build uses, but it isn't a direct dependency. A bare Gradle version
  is recorded as `gte`, because Gradle can raise it during conflict resolution.
  In an existing database, run `krunner file-metadata` before `krunner osi` so
  catalogs synced with an older panopticas are tagged and found.
- **Gradle build files (`build.gradle`, `build.gradle.kts`) are now read**
  (#229). Each dependency a module declares becomes a `direct` row: literal
  coordinates, `$var` versions from `gradle.properties` and simple assignments,
  and `libs.x` / `libs.bundles.x` references with the version from the build's
  catalog. `declared_scope` is the configuration (`testImplementation`, or
  `commonTest.implementation` in a Kotlin Multiplatform build) and `is_dev` is
  set for test configurations, `buildscript` classpath and plugins.
  `platform(...)` is a `bom` row, so a BOM's versions fill versionless rows in
  the same file. `project(...)` and `files(...)` give no row. Build files are
  read, not run: on the development estate 98.7% of package declarations are
  read, the rest are logged with file and line, and a file with declarations
  but none readable is reported as `parse_error`.
- **`kospex sca -package TYPE:NAME` looks up a single package** instead of a
  dependency file, and shows when it was first released (#390), from deps.dev's
  version list. It reports two dates, because the oldest version is often a
  pre-release: the first stable release (`maven:io.netty:netty-handler`
  4.0.0.Final, 2013) and the first version of any kind (4.0.0.Alpha1, 2012).
  Versions deps.dev lists with no publish date are counted and reported, since
  they can be older than the dates shown (numpy has 37). Options that only
  apply to a file (`-save`, `-out`, `-json`, `-scope`) are refused with
  `-package`. Nothing is stored in the database yet.
- **Maven versions set by an imported BOM are now looked up.** A pom dependency
  with no `<version>` whose version comes from an imported BOM (for example
  netty-handler under `netty-bom`) was reported as `no_version`, with no
  advisories. kospex now asks deps.dev which versions that BOM sets and looks
  the dependency up at that version. The pom's declaration stays blank; the
  version used is in `resolved_version`. A BOM deps.dev can't answer for, such
  as a snapshot, leaves the row `no_version` as before. Versions a BOM takes
  from BOMs it imports itself are included, which for `spring-boot-dependencies`
  3.5.7 is 1,478 managed artifacts rather than 356. On the kweb
  `/dependencies/` page such a version is shown greyed, marked `via BOM`, so it
  isn't read as one the pom states.
- **`kospex rebuild` now writes to `kospex.log`.** It used to print to the
  console only, so nothing recorded afterwards that a rebuild had run, and a
  failed repo's traceback was lost. Each run now logs:
  - a start line with the scope as given and the number of repos
  - one line per repo with its status and time. A failure is logged at ERROR
    with its traceback, and a skipped repo at WARNING
  - a summary line with the counts and the total time

  For `developer-stats`, each repo's line, in the log and on the console,
  reports `developers`, `authored` and `merges`. `authored` excludes merges,
  as the commits column in `kospex key-person` does, so the two add up to the
  repo's total commits. For example, 975 + 145 = 1,120 commits:

  ```
  rebuild developer-stats github.com~kospex~kospex ok 0.27s developers=4 authored=975 merges=145
  ```

  A `-dry-run` is logged at DEBUG only. There is no files-changed count: on the
  largest repo tested it would have added about 20 seconds per repo.
- **`kgit sync --org` and `kgit sync --user`** (#335). They list a GitHub
  organisation's or user's repositories, then clone or pull and sync each one.
  The command printed "not yet implemented" before.
  - The listing is saved as a run, with a status per repository, so an
    interrupted sync carries on where it stopped, and a repository that
    fails is recorded and doesn't stop the rest.
  - `-inventory` saves the listing and compares it with what kospex holds,
    without cloning. `-next N` syncs N repositories, most recently pushed
    first, for schedules. `-status` shows progress and failures from the
    database only.
  - Forks are skipped but recorded, with their parent. `-include-forks`, or
    `KOSPEX_CLONE_FORKS_DEFAULT=true` for an installation, syncs them.
  - Giving a user to `--org`, or an organisation to `--user`, is an error
    that names the right flag.
  - Each synced repository gets `repos.provider_repo_id`, GitHub's id for it.
  - Only one sync of an organisation runs at a time; a second one exits 0.
  - See `docs/kgit.md`.
- **DB migration `0012`: groundwork for `kgit sync --org`** (#335). Two new
  tables record an org sync: `org_sync_runs` (one row per listing of an
  organisation or user) and `org_sync_items` (one row per repository in it,
  with its sync status). With them, a sync can be stopped and resumed, or run
  a few repositories at a time. `repos` gains `provider_repo_id`, the
  provider's own id for a repository, which survives renames and transfers
  (#348), and `provider_checked_at`. An existing DB
  needs `kospex upgrade-db -apply`; a new one migrates itself.
- **`/dependencies/` explains an empty table, and both `/dependencies/` and
  `/osi/` say which dependency files kospex can't read yet** (#326, #327).
  A newly synced repo had an empty dependency table with no explanation,
  which looked the same as a repo that declares nothing.
  - When there are no rows, `/dependencies/` says why and what to run. For a
    repo it checks each step in order (synced, file metadata, examined by
    `krunner osi`) and reports the first that is missing, with the commands.
    An org, server or all-repo page suggests `krunner osi` for that scope.
  - On every scope, both pages warn when dependency files have no parser yet,
    with how many and the most common names. On `/osi/` the warning is shown
    outside the collapsed coverage details, whose toggle reads "explain why"
    when there is something to explain.
  - On `/osi/`, the list of those files is headed "Dependencies not
    extracted, format not currently supported". Unscanned files get the same
    "To fix, run:" box as `/dependencies/`: `krunner osi` for the scope, or
    `cd` into the clone and `kospex sca -save` for one file.
  - "Individual Files" on `/osi/` has an "explain column descriptions" link,
    covering Last Commit, Days Ago, Status (with each band's day range: 90,
    180 and 365 days) and Extracted?.
- **`pom.xml` is parsed**, by both `kospex sca` and `krunner osi`. Packages are
  named `groupId:artifactId`, and `<scope>` is recorded in `declared_scope`
  (`test` sets `is_dev`). Versions are filled in from the file's own properties
  and from parent poms inside the same repository. A version that only an
  imported BOM or an external parent supplies is recorded as blank, and reported
  as `no_version`. Imported BOMs get their own row, with a new `package_use` value `bom`
  (`kospex sca -scope bom`), so they are not counted as direct dependencies.
  A pom carrying a DOCTYPE is refused (CWE-776), and so is property expansion
  past a fixed size. A parent is never read from outside the repository,
  including through a symlink.
- **`yarn.lock` is now read**, by both `kospex sca` and `krunner osi` (#229).
  It was recognised but had no parser, so every one was reported as
  `unsupported`. Both formats that share the name are read: Yarn Classic (v1)
  and Yarn 2+ (Berry), for `__metadata.version` 6, 8 and 10. Each installed
  `name@version` becomes a `resolved` row. Install state is left blank, because
  neither format says per entry whether a package is dev or optional. An npm
  alias records both names, as the `package-lock.json` parser does. `patch:`
  entries are recorded as the npm version they patch, and local packages
  (`link:`, `file:`, `workspace:`, `portal:`) are skipped. A file kospex can't
  interpret, such as an unknown Berry version or a v1 line outside the format,
  is reported as `parse_error`, not as empty. On a development estate all 111
  v1 files and 44 Berry files were read (62,237 rows). Rows appear when
  `krunner osi` next examines each repository. See
  `docs/dependency-details.md`.
- **Dependency files newly tagged by panopticas 0.0.22 and 0.0.23 are
  recognised** (#349). panopticas tags about 40 more file names as dependency
  files. kospex knew none of them, so after a re-sync each would have shown on
  `/osi/` and `/dependencies/` as an unrecognised file.
  - `npm-shrinkwrap.json` is read, through the `package-lock.json` parser: it
    is the same format.
  - `.ruby-version` is a runtime pin, like `.python-version` and `.nvmrc`.
  - Yarn's `.pnp.cjs` and `.pnp.loader.mjs` are generated from `yarn.lock`, so
    they are treated as a companion file, like `go.sum`, and not reported as
    lacking a parser.
  - The rest are listed as having no parser yet: Cargo, Ruby (`Gemfile`,
    `Gemfile.lock`, gemspecs), Composer, Pipfile, Poetry, PDM and `pylock`
    lockfiles, Mix, pub, Bun, Deno, sbt, Mill, Gradle lockfiles,
    `pnpm-workspace.yaml` and several .NET formats. Cargo and Ruby parsers are
    tracked in #359 and #360.

  kospex now requires `panopticas>=0.0.23` (was `>=0.0.21`), so the new tags
  never arrive without these entries. As for Gradle catalogs, run
  `krunner file-metadata` on an existing database to tag files synced with an
  older panopticas.
- **Maven version ranges** such as `[1.0,2.0)` are now classified like NuGet's,
  instead of as `none`.

### Changed

- **`kgit github OWNER -sync` runs `kgit sync --org` / `--user`** (#335), so it
  gets that command's saved run, resume, lock and per-repo failure records. It
  used to clone and sync in a loop of its own: a failed page gave a shorter list
  that looked complete, one repo's sync error stopped the run, and for a user it
  synced every repo GitHub listed, including ones the user doesn't own (195 of
  203 for `octocat`). Forks are now recorded but skipped, unless
  `KOSPEX_CLONE_FORKS_DEFAULT=true` or `kgit sync -include-forks`.
  `-sync` can't be combined with `-include-member`, `-out-repo-list` or
  `-ssh-clone-url`.
- **`kgit github USER` lists only the repos the user owns** (#335). GitHub's
  listing for a user also returns repos they collaborate on or reach through an
  organisation (for `octocat`, 8 owned and 203 in all), and kgit showed them all.
  `-include-member` lists them as before. That applies to `-out-repo-list` too.
  An organisation's listing is unchanged. The table's `owner` and `type`
  columns now show each repo's own owner and its account type. They used to
  repeat the account you asked about, so with `-include-member` another
  owner's repo showed you as its owner.
- **`kgit pull --org` takes `acme`, `github.com/acme` and URLs** (#335), as
  `kgit sync --org` does. It used to accept only the org key (`github.com~acme`),
  exit with an error for anything else, and silently find nothing for a key in
  another case (`GitHub.com~Acme`). The value is matched against the orgs
  already in kospex, on any git server and ignoring case, and the key used is
  printed. A name that matches more than one org, a repository or a git server
  is an error saying what to use instead.
- **`kospex sca` shows which version it checked, and why a row is blank.** The
  table has two new columns:
  - `checked at` is the version looked up on deps.dev, which the numbers
    describe. For a range it isn't the declared text: `==8.*` is checked at
    `8.0.0`, and `^1` at the first published 1.x.
  - `resolution` says why a row's numbers are blank, such as
    `no_satisfying_version`.

  `-json` and `-out` gain the same two fields as `resolved_version` and
  `resolution`, the `dependency_data` column names. No existing field is
  renamed or moved, but code that reads those outputs by position will see
  the new columns.
- **The `krunner osi -next` lock takes over a crashed run's lock at once.** It
  now records the host as well as the PID, and if that process is no longer
  running on this host, the next run takes the lock straight away instead of
  waiting out the six-hour bound. Taking the lock is atomic, and a run no longer
  removes a lock another run has taken over. The mechanism is now
  `kospex.run_lock.RunLock`, shared with `kgit sync --org`.
- **The GitHub token can now be set in `GITHUB_TOKEN`**, as the gh CLI and
  GitHub Actions use. kospex reads `GITHUB_AUTH_TOKEN`, then `GH_TOKEN`, then
  `GITHUB_TOKEN`. The first two keep their order, so an existing setup picks
  the same token. `docs/troubleshooting.md` already said `GITHUB_TOKEN`, which
  kospex didn't read, so following it gave unauthenticated requests.
  - An empty value (`export GITHUB_AUTH_TOKEN=`) no longer hides the next
    variable, and surrounding whitespace is stripped, so a pasted or CRLF
    value works instead of failing.
  - `kgit github -test-auth` prints which variable the token came from (the
    name, never the value). A rejected token is reported as `Invalid token`
    instead of the generic failure message a timeout gets.
- **`kospex sca` and `krunner osi` print one `name, version` line per package,
  instead of dumping records** — for example `click, <9,>=8.4.1`.
  - `kospex sca` used to print each package as tab-separated name, version and
    release date. The date is already in the table that follows, so it is
    dropped.
  - `kospex sca` now ends with `Dependency data not saved to db, use the -save
    option to store these results` when `-save` isn't given. With `-json`, this
    line and `Saved N packages to the kospex DB.` go to stderr, so stdout is
    still only JSON. Previously `-json` printed neither.
  - `krunner osi` printed every deps.dev response as a dict. It also dumped the
    matched repositories and every extracted record before the lookups started.
    It now prints the `name, version` line per lookup, and both dumps are gone.
  - The CSV exports, the JSON on stdout and saved data are unchanged.
- **`kospex sca -save` only saves from the checkout kospex synced.** The repo
  is identified by its remote URL, so another clone or copy of a synced repo,
  checked out at a synced commit, used to pass every check and save rows under
  that repo's ID. `-save` now also requires the repo's path to match the one
  recorded at sync, and the file to resolve inside it, which refuses a
  committed symlink to a file outside the repo. A repo with no recorded path is
  refused until it's re-synced. Without `-save`, sca still reads any file.
- **The summary page's status circles fit their counts.** On a large estate a
  four-digit count overflowed the smallest circles. A count is now shortened
  to at most four characters (`2.8k`, `66k`, `1.3M`), with the font sized to
  the circle, and the exact count (`66,362`) is printed under the status name
  and shown in a tooltip. Circle sizes and percentages are unchanged.
- **Tested on Python 3.13 and 3.14, and on Ubuntu 26.04's system Python.**
  CI ran on Python 3.12 only. It now also runs 3.13 and 3.14, and a job in an
  Ubuntu 26.04 container installs kospex into a venv with the distro's own
  Python 3.14 and SQLite, as a user on that OS (or WSL) would.

### Removed

- **`kospex deps -file` and `-dev` are removed; use `kospex sca FILE`.** Both
  ran the same deps.dev lookup, and `sca` also has `-scope` (which replaces
  `-dev`), `-json` and `-save`. Passing `-file` or `-dev` to `kospex deps` is now
  a usage error (exit 2).
  - The `Compliant` / `Non Compliant` percentages and the dependency-author
    counts that `deps -file` printed are gone too. `sca` has no equivalent.
  - `kospex deps -repo` and `-directory` stay. They list the dependency files
    in a repo or directory, without contacting deps.dev.
  - `docs/refreshing-data.md` listed `kospex deps` as writing `dependency_data`.
    It never did; only `krunner osi` and `kospex sca -save` do.

### Fixed

- **Listing your own GitHub account works.** `kgit github YOU`, `kgit sync
  --user YOU` and the old `kgit github YOU -sync` all failed with
  `HTTP 422` when YOU was the token's own account, because kospex sent GitHub
  both `type` and `affiliation`, which GitHub refuses together. Other accounts
  use a different endpoint and were unaffected. Your own listing now asks only
  for the repos you own, unless `-include-member`.
- **Every kospex pull is now fast-forward only.** `kgit clone` and `kgit sync`
  (one repo, `--org` or `--user`), `kgit github -sync`, `krunner git-pull` and
  `kospex-agent` ran a plain `git pull` on an existing clone, which follows your
  `pull.rebase` / `pull.ff` settings. When the remote's history had been
  rewritten (a force-push, or a repo deleted and recreated at the same URL),
  `pull.rebase=true` rebased the clone, dropping the old commits from the
  branch, and `pull.rebase=false` added a merge commit the remote never had.
  The sync that followed recorded the result. They now all run
  `git pull --ff-only --no-rebase`, as `kgit pull` already did, so the clone is
  either fast-forwarded or left as it was. With neither setting, recent git
  already refused these pulls, but older git merges. A clone that can't be
  fast-forwarded is no longer synced: `krunner git-pull` lists it as
  `GIT_ERROR`, and `kospex-agent` logs a warning and doesn't prompt for
  credentials.
- **`versions_behind` counts releases, not pre-releases** (#276). deps.dev
  lists every canary, nightly, release candidate and Go pseudo-version, with
  no pre-release flag, and kospex counted them all. react 16.12.0 showed
  2,730 versions behind; 43 are releases. Each ecosystem's own rule now
  decides what's a pre-release (`kospex/prerelease.py`). Two related fixes:
  - When deps.dev's default version is a pre-release, the count starts at
    the newest release. netty-handler's default is a 2015 alpha, so 4.2.18
    used to read 0 behind.
  - A project on a pre-release now reads unknown (`-`), not a count.

  In one 9,000-package estate, re-counting the same deps.dev data took
  npm's total from 4.38M to 1.10M and Go's from 169k to 9.9k. 3,633 rows
  improve their status on `/dependencies/` and 4 get worse; those 4 now
  count real releases that a pre-release default used to hide. Stored rows
  change when their repo is re-scanned.
- **npm aliases in `package.json` are looked up as the package they install**
  (#350). `"react-17": "npm:react@^17"` installs react, but kospex asked
  deps.dev about a package called `react-17`. Most aliases came back
  `package_not_found`. An alias whose name belongs to an unrelated package,
  such as `string-width-cjs`, came back `version_yanked`. A fork installed under
  the original's name was checked as the original, with the original's
  advisories. kospex now looks up the target and its range, so `^17` is checked
  at `17.0.0`. The row keeps the alias as `package_name` and the declared
  `npm:react@^17` as `package_version`. On a development estate, 110 of 111
  alias rows now resolve, and 7 of them show advisories they were missing.
  Alias entries in lockfiles are unchanged: both names are still recorded, and
  the alias-name row can still be a false `version_yanked` (#405).
- **PyPI ranges are looked up at a version they allow** (#388). kospex used
  the floor as written, which pip doesn't:
  - `click==8.*` was never looked up, so it had no advisory data. It is now
    checked at `8.0.0`.
  - `tqdm>4` and `cffi<2` were checked at `4` and `2`, which those ranges
    exclude. They are now checked at `4.1.0` and `0.1.0`.
  - `setuptools>=77.0` was recorded as yanked, because `77.0` was never
    released. It is now checked at `77.0.1`.

  A range now uses the lowest version in deps.dev's list that pip's own
  specifier logic accepts, and a published floor the range allows is kept as
  before. A range with only an upper bound (`<2`, `!=1.0`) is now checked at
  the first release, the worst case it permits, so after a re-scan it can
  show more versions behind than it did. A range nothing satisfies is
  `no_satisfying_version`, now without a deps.dev lookup, for npm as well.
- **npm ranges are no longer reported as yanked** (#379). A partial range such
  as `^19`, `^1.9` or `<4` was looked up on deps.dev as `19`, `1.9` or `4`,
  which aren't npm versions, and the 404 was recorded as `version_yanked`. In
  one 9,000-package estate that was 1,227 of 1,417 npm "yanked" rows, none of
  them yanked. An npm range is now looked up at the lowest published stable
  version it permits (`^1` → `1.12.0` for `@playwright/test`, which never
  published `1.0.0`), and that version is in `resolved_version`. A range no
  published version satisfies is the new `no_satisfying_version`. Pins, npm
  floors that are published, and other ecosystems are unchanged.
- **`resolved_version` is now the version the numbers describe** (#379). When
  deps.dev resolves a lookup, `resolved_version` holds deps.dev's spelling of
  the version, not what kospex sent: PyPI `>=6` is recorded as `6.0.0`, not
  `6`, and NuGet `13.0.1.0` as `13.0.1`. Those are the same versions under
  each ecosystem's own rules. An unresolved lookup still records what was sent.
  On the kweb `/dependencies/` page, the declared text stays the main value. A
  muted `checked at …` line under it shows the version the numbers are for: on
  every range, and on a pin only when deps.dev spells it differently. A "Show
  table explanation" link under the page heading explains that a range's
  versions behind and advisories are for the oldest version it allows, which may be older than the version
  installed.
- **`versions_behind` no longer counts a package's whole history when the
  version is spelled differently** (#378). `3.0` vs `3.0.0`, a bare `6`, and
  PEP 440's `2026.3.post1` vs `2026.3.0.post1` never matched, so the count ran
  to the end of the release list: `sphinx>=9` reported 347 behind instead of 7.
  kospex now matches deps.dev's own spelling of the version, and reports
  `versions_behind` as unknown, not maximal, if a version still isn't listed.

  Both fixes apply as repos are re-enriched (`krunner osi`, `kospex sca -save`);
  stored rows keep their old values until then.
- **A tag panopticas has retired can be queried again** (#317). `/tag/Claude Code`
  returned 404 "unknown Tag", although files recorded before panopticas renamed
  it to `Claude` still carry it. It now lists those repositories, with a note
  that the tag is retired and a link to its replacement. `/tags/` lists retired
  tags in their own section. A change of case alone (`eslint` to `ESLint`) is
  not listed: both spellings already worked.
- **The `/tags/` columns have space between them again.** The page uses
  `gap-x-8`, which the shipped stylesheet didn't contain, so the three columns
  ran together. The stylesheet is rebuilt.
- **The "See Files" page for a tag or technology says what it is filtered to.**
  `/tag/{tag}?repo_id=...` and `/tech/{tech}?repo_id=...` were headed only
  "Repository Files". They now have the same server / org / repo breadcrumb
  as the repository pages, name the tag or technology, and link back to the
  listing across all repositories.
- **File links on `/files/repo/` work.** Every file name linked to
  `/repo/<file path>`, which is not a page, so each was a 404. They now link to
  the file's collaboration page, `/file-collab/{repo_id}/?file_path=...`, as
  the commit page does.
- **The `/tenure/` page no longer returns HTTP 500 when there are no commits**
  (#206). That included the unscoped page on a fresh install, before anything
  was synced. It now shows `No commits synced yet.`, or `No commits synced for
  this repository.` (or organisation, server, developer) for a known scope
  with no commits. An id that isn't in the database (a typo or stale link)
  returns 404, naming the id.
- **`/tenure/` with a developer id returns 404, not HTTP 500.** Tenure is per
  repository, organisation or server, and the page now says to use
  `/developers/` for a developer, as `/summary/` does.
- **kweb pages return 404 for a repository, organisation or server id that
  isn't in the database**, instead of an empty page with HTTP 200 that looked
  the same as a real one with no data. For example `No repository with ID
  'github.com~acme~nope' in the kospex database. Check it for a typo.` This
  covers `/repo/`, `/org/`, `/orgs/`, `/repos/`, `/summary/`, `/summary2/`,
  `/developers/`, `/developers/active/`, `/key-person/`, `/commits/`,
  `/history/`, `/hotspots/`, `/files/repo/`, `/landscape/`, `/osi/`,
  `/orphans/`, `/metadata/repos/`, `/bubble/`, `/treemap/`, `/graph/`,
  `/collab/graph/` and `/file-collab/`. `/commit/` also returns 404 for a
  commit hash that isn't in the repository. `/dependencies/` instead explains that
  the repository isn't synced and what to run (see above).
- **Maven `.Final` and `.RELEASE` versions are looked up on deps.dev.** Versions
  like netty's `4.2.18.Final` were recorded as `unresolved_spec` without
  deps.dev being asked, so these production releases had no advisory count.
- **A Maven `-SNAPSHOT` version is no longer reported as yanked.** A snapshot is
  never published to Maven Central, so deps.dev answered 404, and kospex read
  that as a withdrawn version. Snapshots are now `unresolved_spec`, and no
  lookup is made.
- **`kgit github` no longer treats a partial repo listing as complete.** A
  timeout, server error or rate limit on any page of the listing used to end
  it quietly, so the table, `-out-repo-list` and `-sync` worked from a shorter
  list with nothing saying repos were missing. It now stops with an error
  naming the page and the reason, and writes and syncs nothing. A failed lookup
  of the org or user no longer reports `Could not find user or organization`
  either; that message is now only for a genuine 404.
- **GitHub's secondary rate limits are recognised.** kospex only recognised
  a `403` with `X-RateLimit-Remaining: 0`. A secondary limit, which GitHub
  returns as a `429` or a `403` with `Retry-After` or a "secondary rate limit"
  message, was treated as an ordinary HTTP error, so a listing's error named
  the HTTP status rather than the rate limit. Both limits now stop the run as
  a rate limit. A `Retry-After` of 60 seconds or less is waited out once
  before giving up.
- **`kospex rebuild developer-stats` no longer empties the file-level
  columns** of `developer_stats` (#352). It rewrote each repo's rows without
  `additions`, `deletions` and `unique_files` (all time and 90 days), which
  stayed NULL until the repo's next sync. To repair a DB that was rebuilt
  before this fix, run the rebuild again, or sync the affected repos.
  - Sync and rebuild now refresh developer stats through one method,
    `KospexQuery.refresh_developer_stats()`, which writes every column in one
    transaction per repo. The two used to repeat the steps separately, and the
    rebuild's copy had lost one of them. A sync that fails partway through this
    step now leaves the repo's previous stats in place, rather than rows
    without their file-level columns.
  - `update_developer_file_stats()` no longer commits on every developer row,
    and no longer commits a transaction its caller has open.
- **The commit history page (`/history/REPO_ID`) shows periods with no
  commits.** Only months or years with commits were plotted, so the bars on
  either side of a quiet stretch sat next to each other and the gap was
  invisible. Every period between the first and last commit now appears, at
  zero where nothing landed, in both the monthly and yearly views. The
  "average per period" figure now divides by every period in that span, so it
  is lower for a repo with gaps.

### Security

- **GitHub request errors no longer print the token** (CWE-532). When
  `requests` refuses an `Authorization` header value, its exception message
  quotes the value, and kospex printed that message. The token is now
  redacted from every printed request error.
- **Reading a `package-lock.json` no longer takes quadratic time on a long
  `resolved` URL** (CWE-1333). The pattern that takes the version from a
  tarball URL was searched without a left anchor, so it retried from every
  `-` in the value. A lockfile in a scanned repository could make `kospex sca`
  and `krunner osi` spend time that grew with the square of a `resolved`
  value's length. The version is now found with one linear search of the
  URL's last path segment. It returns the same version as before across
  22,841 real `resolved` URLs. `yarn.lock` uses the same code.

## 0.2.0 - 2026-10-25

### Highlights

**Upgrading an existing database takes two commands, in this order.** Back up
`~/kospex/kospex.db` first:

```bash
kospex upgrade-db -apply
kospex rebuild developer-stats -all
```

Migration `0011` is required: without it every sync fails at its
developer-stats step. The rebuild is required too, or the counts on `/` and
`/summary/` are wrong. Details are under *Upgrade notes*.

- **Some commands and pages now report a failure where they used to return an
  empty success.** `developers`, `tech-landscape` and `hotspot` exit 1 for a
  `-repo` that was never synced. `/dependencies/{id}` and `/osi/{id}` return 400
  for an author id, `/collab/` returns 404 for an unknown repository, and routes
  return their real 4xx instead of 500. Scripts that check exit codes, and
  alerts on 5xx, will see the difference.
- **`kospex sca` no longer saves by default.** Pass `-save`, which refuses
  unless the repository and its HEAD are synced and the worktree is clean.
  `-scope` replaces `-dev`.
- **kweb answers only to `127.0.0.1` and `localhost`, and sends no CORS
  headers** (CWE-346). Set `KOSPEX_WEB_ALLOWED_HOSTS` to reach it by another
  name, for example behind a reverse proxy or from another Compose service.
  kweb now exits with code 3 when it can't start.
- **More of the dependency tree is read.** `package-lock.json` (v1–v3) and
  `uv.lock` are parsed, and multi-document `pnpm-lock.yaml` files are read in
  full. Lockfile rows record whether a dependency is dev-only, optional, or runs
  an install script (migration `0009`). A manifest kospex can't read is now
  reported as `parse_error`, not as one that declares nothing.
- **`krunner osi -next N` scans dependencies in batches suited to cron**, least
  recently examined first. `-max-seconds` bounds a run, and per-run
  diagnostics go to `osi_runs`.
- **Panopticas tags in the web UI: `/tags/` and `/tag/{tag}`.** `?absent=true`
  on tag and technology pages lists the repositories that *don't* have one,
  such as every repo without a Dependabot file.
- **`kospex rebuild` recomputes derived data from the database without
  re-syncing.** The first task is `developer-stats`.
- **Faster.** The summary pages count statuses in 0.19s rather than 1.81s on
  1.1M commits. Repeat loads of `/` and `/repos/` are cached. `krunner osi`'s
  read path drops from 11.5s to 0.4s on 167 repositories.
- **Removed or disabled:** the DuckDB proof of concept (`kgit sync-repo` and
  `kospex init-duckdb`; `duckdb` is no longer a dependency), kweb's package
  check page, and `kospex advisory-history`, pending its redesign.
- **Dependency minimums raised**, including click 8.4.1, fastapi 0.140,
  uvicorn 0.52 and requests 2.34. certifi 2026.10.19 or later is now a direct
  dependency. Git metadata is printed literally rather than parsed as console
  markup (CWE-150).

### Upgrade notes

**Breaking: an existing database needs two steps, in this order.** There are
five schema changes, one required data rebuild and one optional clean-up.
Newly created databases need none of this.

```bash
kospex upgrade-db -apply                  # back up ~/kospex/kospex.db first
kospex rebuild developer-stats -all       # seconds; reads the DB only, no clones
```

- **The rebuild is required.** kweb's `/` and `/summary/` now count statuses
  from `developer_stats` (see *Changed*), with no fallback to the old queries.
  Rows written by earlier versions hold author-time dates, so until they are
  rebuilt the summary counts are wrong: some developers land in the wrong
  status, and a repo with no stats rows is left out. `kospex system-status`
  shows how many repos still need it under "Summary stats coverage". Re-syncing
  every repo (`kgit pull --all`) also rebuilds them, but takes far longer.
- **The optional clean-up** clears the stored `''` described under *Fixed* for
  [#258](https://github.com/kospex/kospex/issues/258). It is not needed for
  kospex to work, and [`docs/refreshing-data.md`](docs/refreshing-data.md) has
  the SQL and the reason the figures depend on `latest`.

- **`0007`** adds an index to `file_metadata`. Index only: no rows are read,
  rewritten or deleted, and a database left un-upgraded keeps working, just
  without the speed-up.
- **`0008`** adds the `osi_runs` table and its index, used by `krunner osi -next`
  for per-run diagnostics. A new empty table: nothing existing is touched, and a
  database left un-upgraded keeps working — `-next` logs that it could not record
  diagnostics and carries on scanning, because the scan is the product and the
  diagnostics are not.
- **`0009`** adds `is_dev`, `is_optional` and `runs_install_script` to
  `dependency_data`, for the lockfile install state described under *Added*
  below. Columns only, defaulting to NULL, which means *unknown* rather than
  false: nothing existing is rewritten, and a database left un-upgraded keeps
  working — the scanners record name and version as before and simply store no
  install state. Re-running `krunner osi` after the upgrade is what populates
  them for lockfiles already scanned.
- **`0010`** adds `finished_at` to `osi_runs`, because `started_at` was recording
  the finish (see *Fixed*). A column only, defaulting to NULL: nothing existing is
  touched, and a database left un-upgraded keeps working — `-next` logs that it
  could not record diagnostics and carries on scanning. Rows written before the
  upgrade keep a `started_at` that is really a finish time and are deliberately
  not backfilled, because `duration_ms` excludes time the machine spent asleep, so
  the true start cannot be recovered by subtraction. `DELETE FROM osi_runs` is the
  clean option if you would rather start the diagnostics over.
- **`0011`** adds a covering index on `commits`, and two columns,
  `first_authored` and `last_authored`, to `developer_stats`. The index is
  about 4% of the database size and took 4.6s to build on a 1.1M-commit
  database. It makes per-row commit writes during sync about 26% slower. The
  columns default to NULL and are filled by `kospex rebuild developer-stats`
  (or each repo's next sync). **Unlike the others, this one is required:** sync
  writes the two columns, so on a database without `0011` every sync fails at
  its developer-stats step.

Otherwise what changes is how kospex *responds* when it cannot answer a
question. In four places it previously returned something that looked like an
answer; it now says it cannot. Each is a fix, but each can break a caller that
was relying on the old, wrong success.

1. **Three CLI commands now exit 1 for a repo that is not in the database.**
   `developers`, `tech-landscape` and `hotspot`, when scoped with **`-repo`**
   (`-repo_id` is unaffected), previously printed an empty result and exited 0
   for a repository kospex had never synced — indistinguishable from one that is
   synced and genuinely dormant. They now print what is wrong and exit 1.
   **A script that ran these and checked the exit code will now see a failure
   where it previously saw success.** That is the point — the old success was
   reporting "no developers" for repositories with recent commits — but a
   pipeline that treats any non-zero as fatal will stop where it used to
   continue. `tech-landscape` is the sharpest change: it previously printed an
   empty table with no message at all.

2. **`/dependencies/{id}` and `/osi/{id}` return 400 for an author email.**
   A base64-encoded author email in the path is a scope these pages cannot
   apply. They previously ignored it and rendered **every row in the table** —
   852 rows on a 111-repo estate, identical to no filter at all. Any bookmark,
   link or script hitting those URLs with an author id now gets a 400 instead of
   a page full of unfiltered data.

3. **`/collab/{repo_id}` returns 404 for an unknown or malformed id.**
   It previously rendered an empty table, which reads as "this repository has no
   collaborators". Both an unparseable id and a well-formed id for a repository
   not in the database now 404, with different messages.

4. **Routes now return their real status code instead of 500.** A route raising
   a deliberate 404 or 400 had it converted to a 500 by its own error handler.
   **If you alert on 5xx, expect that signal to drop** — some of what was
   reported as kospex failing was a malformed request. `/file-collab/` without a
   `file_path` is the clearest example: it returned 500 and now returns 400.

5. **`kospex sca` no longer saves by default, and its output and flags changed**
   ([#237](https://github.com/kospex/kospex/issues/237)). **A script calling
   `kospex sca FILE` that relied on it writing `dependency_data` must now pass
   `-save`** — and `-save` refuses (exit 1) unless the repository and its HEAD
   commit are synced and no tracked file is modified. `-dev` is gone, replaced
   by `-scope` (default `direct`, so dev dependencies are no longer shown by
   default). The `-out` CSV, which previously wrote nothing, now writes the
   table's columns: **no `authors` or `malware` column, and `days_ago` is a
   whole number**. `-malware` is accepted but ignored. Details under *Changed*.

6. **`kweb` exits with code 3 when it can't start**, for example when its port
   is already in use. uvicorn 0.50 made 3 its exit code for every startup
   failure, and kospex now requires uvicorn 0.52 or later. A service manager or
   script that checks for a particular non-zero code should accept 3.

### Added

- **Panopticas tags are reachable from the web UI: `/tags/` and `/tag/{tag}`**
  ([#293](https://github.com/kospex/kospex/issues/293)).
  `file_metadata.tech_type` holds the tags panopticas assigns from a filename —
  `AI`, `license`, `Dependabot`, `llms.txt` and ~60 others — and nothing
  rendered or filtered on it. `/tech/{tech}` could not: it filters `Language`,
  and a tag is not a Language. The AI signal in particular is in the *filename*,
  so `scc` records `CLAUDE.md` as Markdown while panopticas tags it `AI`;
  `/tech/AI` returned 200 with zero rows, which reads as "no repositories have
  AI" when 51 of them do.

  Deliberately a separate route rather than a fallback inside `/tech/`: **9
  names are both a Language and a tag** and count very different things — `Go`
  is 24,236 files as a Language and 345 as a tag. A route guessing between them,
  in either order, would not be a page anyone could trust.

  `/tags/` lists the vocabulary in three alphabetical columns, so no listed tag
  can 404 — it is the same set `where_tag()` validates against. It lists what
  panopticas *can* assign, which is deliberately not "the tags in this
  database"; counting the tags actually present needs the per-row split
  described in [#322](https://github.com/kospex/kospex/issues/322). Neither
  route is in the header nav or `sitemap.xml`.

- **`?absent=true` lists the repositories that do *not* have a tag or
  technology**, on both `/tag/{tag}` and `/tech/{tech}`. The adoption question —
  "everyone should have a Dependabot file" — is only answerable from the
  complement, so the positive listing reports both sides and links across: *122
  repositories with this tag, 252 repositories do not have files with this tag*.
  The absent page states its denominator and says so in its heading (*Tag:
  Dependabot is not present*).

  **The denominator is repositories with current `file_metadata`, not the
  `repos` table.** A repository whose file metadata was never collected cannot
  be said to be *missing* a tagged file — "we have not looked" is a different
  finding from "it is not there", and conflating them would put false entries in
  a compliance list. `/tech/` shares the same denominator, because `Language`
  and `tech_type` are columns of the same table.

  In the absent view `# Files` is the repository's total current file count, not
  a count of tagged files, which would be zero on every row. The page says so,
  since a non-zero count beside a repository that has none of the tag otherwise
  reads as a contradiction.

- **`kospex rebuild <task>` recomputes derived data without re-syncing.** It
  takes a scope, exactly one of `REPO_ID`, `-all`, `-org ORG_KEY` or
  `-server SERVER`, so nothing is rebuilt estate-wide by accident. `-dry-run`
  lists the repos in scope without changing anything. Each repo is rebuilt
  independently: a failure is reported and the rest carry on, and the command
  exits 1 if any failed. The first task is `developer-stats`, which reads only
  the database, so it needs no clones, network or credentials. `kospex rebuild
  list` shows the tasks, the tables each writes and whether it needs a clone.
  Further tasks (file metadata, repo status) are planned on the same pattern.

- **Lockfile install state is recorded: `is_dev`, `is_optional`,
  `runs_install_script` (migration `0009`).** Lockfiles state per entry whether a
  dependency reaches production, whether it installs at all, and whether it
  **executes code at install time**. kospex read the name and version and discarded
  the rest. `requirements_type` cannot carry these — its `dev` value means
  "declared as a devDependency", and a transitive entry has no declaration of its
  own, so on one real repository 870 dev-only transitive packages were recorded
  identically to the 1169 production ones. `runs_install_script` is the notable
  one: it answers "which of these executes during install", which is what
  distinguishes a compromised package that ran from one merely present in a tree.

  **NULL means unknown, not false.** A manifest declares intent, not install state
  — `requirements.txt` cannot say whether a package runs an install script — and
  `lockfileVersion: 1` `package-lock.json` files record no flags at all. Claiming
  `false` there would assert something the file does not say. Same distinction
  `resolution` draws for the resolve layer and `last_checked` for staleness.

  Populated by the pnpm extractor today; named format-neutrally so the parsers in
  #229 land in the same columns rather than inventing their own.

  **`declared_scope` holds the raw string the file used**, verbatim, in that
  format's own vocabulary — `dev`, `optional,requiresBuild`,
  `snapshots:optional`, and later Maven's `provided` or a Python extra's name.
  The booleans are a projection of it. The column exists because every mapping
  error in building them happened at write time, where it is unrecoverable:
  pnpm's `requiresBuild` is not npm's `hasInstallScript` (it additionally covers
  native modules with no scripts), and an absent key means false in pnpm v6 but
  unknown in v9. With the declared string stored, a mapping that turns out wrong
  is a query to correct rather than a re-parse of every lockfile in an estate.
  `docs/dependency-flags.md` is the column's reference page, carrying each
  format's own definition, quoted and linked.

  **Install state is read per lockfile version, because where it lives is a
  version fact, not a pnpm fact.** v5/v6 put all three flags in `packages:` and
  omit a key when false, so absence there is a genuine no. v9 moved the resolved
  graph to a separate `snapshots:` section and records none of them in
  `packages:` — so v9 reads `optional` from `snapshots:` and leaves `is_dev` and
  `runs_install_script` NULL, dev-ness being derivable only by walking the graph
  from each importer's `devDependencies` and built packages not being tracked in
  the lockfile at all. A package counts as optional only if **every** resolution
  path to it is optional: peer-dependency suffixes put one `name@version` in
  `snapshots:` several times and the variants can disagree, and one required path
  means it installs.

- **`krunner osi -next N` — batched, cron-friendly dependency scanning.** `osi -all`
  is a single sweep that takes hours on a large estate, so it cannot run from a
  scheduler and is all-or-nothing when it fails. `-next N` processes the N
  repositories least recently examined, so a schedule of small runs converges on
  full coverage. Composes with a scope: `-next 10 github.com~acme`.

  Three things make it safe to schedule. It **exits 0 when nothing is due**, where
  `-all` exits 1 on "No results" and would report a failure on every tick once the
  estate is current. It takes a **run lock** and exits 0 if another run holds it,
  since overlap is normal under a short interval; a lock older than 6 hours is
  taken over, because one crashed run blocking the schedule forever is worse than
  a double scan. And it **writes no CSV by default** — `-csv` opts in, writing one
  `OSI-<repo_id>.csv` per repository to the assessments directory only, so a
  scheduled run cannot overwrite a full `OSI-all.csv` export.

- **`-max-seconds` bounds a batch by time as well as by count.** Measured per-repo
  cost spans four orders of magnitude — 2ms for a repository with no dependency
  files against 109s for a monorepo with 215 of them and 1101 packages — so a
  fixed `N` gives no predictable tick duration. The budget is checked *between*
  repositories: one in flight always finishes, because abandoning it would either
  save rows with no outcome recorded or record an outcome for work not done. A tick
  can therefore overshoot by the cost of one repository, sometimes greatly (a 10s
  budget produced a 109s tick), and the run says which repository did it.

- **Extraction outcomes are recorded ([#148](https://github.com/kospex/kospex/issues/148)).**
  A manifest producing zero dependency rows used to mean several different things
  with nothing recording which — most sharply `empty` (genuinely declares nothing,
  fine) against `parse_error` (the parser raised and was silently skipped, a
  defect). Six outcomes now distinguish them: `extracted`, `empty`, `unsupported`,
  `unclassified`, `not_a_manifest`, `parse_error`, modelled on
  `dependency_data.resolution`, which already does this one layer later. Stored
  per repository in `observations`, no schema change. Classifying the 12,666
  dependency-tagged files on a few-hundred-repo estate gives 85.6% `extracted`,
  9.1% `empty`, 3.0% `not_a_manifest` (`go.sum`, `dependabot.yml`, `Dockerfile`,
  runtime pins), 2.0% `unsupported`, 0.2% `unclassified` (`setup.py`, `setup.cfg`
  — [#137](https://github.com/kospex/kospex/issues/137)) and 0.06%
  `parse_error`, all eight of which are deliberately malformed test fixtures.
  Three formats remain `unsupported` after the parsers added in this release:
  `yarn.lock`, `build.gradle` and `pom.xml`. Separating `not_a_manifest` out
  makes the `unsupported` figure an honest parser backlog rather than an inflated
  one.

  The distribution was measured before the `uv.lock` parser below landed, so the
  24 `uv.lock` files it counts under `unsupported` now extract.

- **Per-run diagnostics in a new `osi_runs` table (migration `0008`).** One row
  per `(run_id, repository)` with duration, files, packages, deps.dev requests
  actually made, and outcome. The log lines cannot answer what only exists across
  runs: what `N` fits an interval, whether a repository is getting slower, whether
  the response cache is working, whether the schedule is completing passes.
  `observations` cannot hold it — its primary key includes `latest`, so it keeps
  one current row per key. `lookups` counts cache misses separately from
  `packages` written, which makes cache effectiveness measurable: a first real run
  shows 76% of babel's 1101 package lookups served from cache.

- **`package-lock.json` is now parsed** ([#229](https://github.com/kospex/kospex/issues/229)).
  The extractor registry has classified npm lockfiles since July 2026 without
  being able to read one, so a repository whose only manifest was a
  `package-lock.json` produced no dependency rows at all. All three lockfile
  versions are read: v3 and v2 from `packages:`, v1 from its nested
  `dependencies:` tree. A v2 file's duplicate `dependencies:` tree is ignored,
  since it describes the same closure.

  The four install-state columns from migration `0009` are populated —
  `is_dev`, `is_optional`, `runs_install_script` and `declared_scope` — so npm
  rows now answer the same questions as pnpm rows. Three npm-specific points
  are worth knowing before querying them:

  - **`devOptional` records `is_dev=1` with `is_optional` NULL.** It is npm's
    third state rather than the union of the other two: it never co-occurs with
    `dev` or `optional`, and means "reachable only via a dev path *or* an
    optional path" without saying which. The package does not reach production,
    but whether it may fail to install is genuinely unstated, so NULL.
  - **An npm lockfile kospex cannot read is reported as `parse_error`, not
    `empty`** (CWE-703). `empty` means "examined, nothing to find", so a file
    whose dependencies were never read must not claim it. An unsupported
    `lockfileVersion`, a missing one or malformed JSON now raise, and
    `lockfileVersion` itself is read liberally so `"3"` works as well as `3`.
    `kospex sca` previously called parsers with no guard and would have crashed
    on this; it now reports the file and continues, which is what the `krunner
    osi` path has done since #148. Genuinely empty lockfiles still report
    `empty`.
  - **An aliased dependency is recorded as the package it actually is.**
    `npm i foo@npm:bar` installs *bar* at `node_modules/foo`, and npm names the
    real package in a `name` field on that entry. Reading the install path
    instead would record a package that is not on the registry, so its deps.dev
    lookup returns nothing and the row shows no advisories for something that is
    genuinely installed. 30 entries on a reference estate are aliases. The alias
    is still matched when deciding `direct` / `dev`, since a project declares an
    aliased dependency by its alias. v1 encodes the same thing as
    `version: "npm:bar@1.2.3"`, which is parsed rather than stored verbatim.

    Because a lockfile is untrusted input and no field of it corroborates
    another (CWE-807), **every identity an entry asserts is recorded** — the
    install path, the `name`, and the package named in the `resolved` URL — with
    none treated as authoritative. They almost always agree, so this is one row
    per package in practice; across a reference estate it adds 32 rows out of
    13,739. A row named for an install-path alias may not be a real registry
    package and will carry no advisory data; the row under the real name is the
    one that answers the security question.
  - **A package reached by several install paths is reconciled, not
    overwritten.** `packages:` keys are install paths and the primary key has
    no path column, so the same `name@version` at two depths collapses to one
    row. `dev` / `optional` / `devOptional` are true only when *every* path
    agrees — one production path means the package ships — while
    `hasInstallScript` / `peer` / `inBundle` are true if any path says so.
  - **`lockfileVersion: 1` rows are all `transitive`.** v1's top level is the
    hoisted install set rather than the declared set, so a direct dependency
    cannot be told from a transitive lifted to the root. `is_dev` is still
    populated; `runs_install_script` is NULL, because v1 has no
    `hasInstallScript` field.

  Expect a larger first scan. On a reference estate this adds ~13,700 rows from
  ~7,400 distinct packages, around 5,900 of which have never been looked up, so
  the first sweep does that many deps.dev calls.

  `docs/dependency-flags.md` carries the measured per-key inventory and the
  per-version detail behind all of this.

- **`uv.lock` is now parsed** ([#229](https://github.com/kospex/kospex/issues/229)).
  Registered since July 2026 but unreadable, so every `uv.lock` reported
  `unsupported` — and it reaches more repositories than any other unread format,
  at one file per project. The full locked closure is read: **2,406 rows from 24
  files**, being 2,434 `[[package]]` entries less the 28 that are the project
  itself and its workspace members.

  `is_dev`, `is_optional`, `declared_scope` and `requirements_type` are populated
  by walking the dependency graph from the project, because `uv.lock` states
  install state nowhere per package — it is a graph, not a flag list. The flags
  were validated against uv's own output, keyed by `(name, version)`: all 2,406
  rows agree with what uv's runtime, `--all-extras` and `--all-groups` exports
  imply (388 runtime, 430 optional, 1,446 dev, 142 both).

  - **The format gates were measured against uv 0.11.11**, by running
    `uv export --frozen` over perturbed copies of a real lockfile rather than by
    reading a spec. uv refuses `version` ≠ 1, a non-integer `revision`, an empty
    file and UTF-16, and so does the parser. uv *reads* `revision = 99`, a
    missing `revision` and a UTF-8 BOM, and so does the parser. **This
    deliberately departs from the `package-lock.json` precedent** of refusing an
    unknown version field: here, refusing would be a false positive against the
    tool that owns the format.
  - **An unreadable `uv.lock` raises rather than returning `[]`** (CWE-703), so
    it reports `parse_error` and not `empty`. `[]` is reserved for a lockfile
    that genuinely locks nothing but the project itself.
  - **First-party entries produce no record.** `source = { editable }` and
    `{ virtual }` are the project and its workspace members, matching how pnpm
    treats local workspace directories. All 13 version-less entries on the
    estate are first-party, so no version fallback is needed.
  - **`declared_scope` over-lists on 15 of 2,406 rows.** The walk ignores
    environment markers, so it lists a group whose path uv prunes as impossible —
    a Python-version contradiction (13 rows) or a `conflicts` declaration (2). It
    never under-lists and never changes a flag. Documented rather than fixed:
    marker-aware walking needs an environment enumeration that could *under*-list,
    which is the worse failure.

  Git-sourced entries are recorded, since deps.dev answers by name and version
  rather than by source — a git fork resolves against the registry's release of
  the same version, so its advisories are upstream's. The source itself is not
  stored.

  `docs/dependency-details.md` carries the per-decision detail and the drift watch
  for what is deliberately not read.

### Changed

- **An unknown tag or technology is a 404, not an empty table.** `/tag/{tag}`
  rejects a tag panopticas does not define, and `/tech/{tech}` a technology no
  current file has — on the listing, the absent view and the file drill-down
  alike. A 200 with no rows is the failure mode these routes exist to remove: it
  reads as "no repositories have this". The message names what was asked for
  ("Fortran is an unknown Technology or Language."), because the address bar
  shows the percent-encoded form rather than what was meant.

  Two consequences worth knowing. `Language = ?` has always been
  case-sensitive, so `/tech/python` is now a 404 where it was a 200 with an
  empty table — both say "wrong URL"; the 404 says it legibly. And a tag
  panopticas has *retired* 404s alongside a typo, because `get_tags()` reports
  only the current vocabulary
  ([#317](https://github.com/kospex/kospex/issues/317)).

- **kweb's package check is disabled: `/package-check/` and
  `/package-check/upload` are commented out and now return 404.** The page let
  you drop a single dependency file to analyse it, but nothing linked to it and
  it was not in use. It will be refactored before it returns. The route code,
  `templates/package_check.html` and its status classifier remain in the source,
  and the route is removed from the page list in `docs/kweb/index.md`. To check a
  file, sync the repo that contains it and use `/dependencies/`.

- **The DuckDB proof of concept is parked: `kgit sync-repo` and
  `kospex init-duckdb` are commented out, and `duckdb` is no longer a
  dependency.** Both commands were labelled experimental, and nothing in
  reporting or the web UI read what they wrote; kospex stores git history in
  SQLite (`kospex.db`). Installing kospex no longer pulls in the duckdb native
  library. The `GitDuckDB` and `GitIngest` modules remain while DuckDB is
  researched further for feasibility and usefulness; to use them, install
  `duckdb` yourself. An existing `~/kospex/kospex-git.duckdb` is left in place.
- **`kgit status` and `kgit pull --check` print rich tables instead of
  PrettyTable, and the `--check` column `age` is renamed `fetch_age`.** The
  column always measured days since `last_fetch` — when kgit last cloned or
  pulled the repo — not since the last sync or commit, and the new name says
  so. A repo kgit has never cloned or pulled still shows `never`, even if it is
  synced. Piped or redirected output is printed at the table's full width, so
  long `repo_id`s are not cut off with `…`, as they had never been with
  PrettyTable. `kgit status` also shows directory sizes in MB to three decimal
  places (they were KB) and the execution time to four.
- **`kospex key-person` prints a rich table instead of PrettyTable, and no
  longer dumps the raw rows above it.** Columns and alignment are unchanged.
  Piped or redirected output is printed at the table's full width, so long
  author emails are not cut off with `…`.
- **`kospex key-person -repo_id SERVER~ORG~REPO`** runs the analysis for a repo
  that need not be cloned on disk: the command only ever read the kospex
  database, and the directory was used just to work out the `repo_id`. A
  `repo_id` the database has never seen, or one with no commits recorded, now
  exits 1 and says which, with the command to fix it, instead of printing an
  empty table that looks like a dormant repo. With neither a directory nor
  `-repo_id` it prints its help and exits 2, rather than silently using the
  current directory: pass `.` for that. Run on a directory, it now ends
  with a note that the directory only supplies the `repo_id` and the figures are
  from the database's last sync of it, with that sync's date: commits made since
  are not counted until the repo is synced again.
- **`kospex advisory-history` is disabled until its redesign**
  ([#282](https://github.com/kospex/kospex/issues/282)). It now exits 1 with a
  notice on stderr instead of running. It crashed with `IndexError` on the
  first scoped npm or Maven version (`@babel/core`,
  `org.apache.logging.log4j:log4j-core`), fetched every version rather than the
  "previous 10" its help promised, in deps.dev's alphabetical order rather than
  release order, and printed each version's raw deps.dev response. Its options
  are kept, so existing invocations get the notice rather than a usage error.
  The redesigned command — a window of recent versions ordered by publish date,
  a table, and `-json` — is planned for Q4 2026.
- **Dependency minimums raised.** Each minimum is now one of the three newest
  releases, or a release from the last three months: click 8.4.1, packaging
  26.1, python-dotenv 1.2.2 (clears GHSA-mf9w-mj56-hr94), requests 2.34.0,
  rich 14.3.3, fastapi 0.140.0 and uvicorn 0.52.0. click, requests, uvicorn,
  prettytable and PyYAML were exact pins and are now ranges. Tested at both
  the minimum and the newest version allowed.
- **certifi is now a direct dependency, at 2026.10.19 or later.** It came in
  through requests before. Listing it means upgrading kospex also upgrades an
  older certifi that is already installed. 2026.10.19 removes emSign root CAs
  whose intermediate CA keys were compromised (GHSA-6q48-6c7w-9gw2).
- **`kospex sca` output, scope and saving reworked**
  ([#237](https://github.com/kospex/kospex/issues/237)). sca is an analyst's look
  at a dependency file, not a way to record work in progress, so it now behaves
  like one:
  - **Output.** The file path, one tab-separated line per package (name, declared
    version, release date), then a rich table, then one line naming the scope
    shown and the other scopes the file holds with their counts. The Python
    dict dump of every enriched record — printed twice for a file inside a git
    repository — is gone. Missing values show as `-`, not `None`.
  - **`-scope`** replaces `-dev`, which could not be turned off. A comma-separated
    list of `direct`, `dev`, `peer`, `optional`, `transitive`, `unknown` (no scope
    recorded) or `all`; default `direct`. It filters what is shown — the table,
    `-json` and `-out` — and never what is extracted or saved.
  - **`-json`** prints the table rows as JSON on stdout and nothing else;
    informational lines go to stderr, so `kospex sca -json FILE > sca.json` works.
  - **`-save` is opt-in, and guarded.** It was declared as an option with a value
    defaulting to on, so it could not be switched off. It is now a flag, and it
    refuses before any deps.dev lookup when the file is not in a git repository,
    the repository or its HEAD commit is not in the kospex DB, the worktree has
    modified or staged files, or the file itself is untracked. A saved row is
    keyed on the HEAD hash, so it must describe a commit kospex knows, read from a
    worktree that matches it. Untracked files elsewhere do not count.
  - **Columns.** `authors` is dropped: it counted authors of the package's source
    repo only when that repo happened to be synced locally, so it read 0 or `-`
    for nearly everything. The `kospex deps -file` table shares these columns and
    loses it too; `deps` still computes the value for its author ratio.
    `malware` is dropped: the lookup behind it is a deprecated service, and
    `-malware` now prints a notice and is ignored. `days_ago` is the whole
    number of days since the release of the version looked up — the floor of a
    range — and blank when there is none; it was a two-decimal float.
  - **`-out`** writes a CSV of the table. It was read into a variable that nothing
    used, so it never wrote a file.

- **The external response cache TTL is a day, not an hour, and is now
  configurable.** Every deps.dev and PyPI lookup goes through
  `url_request_with_status()`, whose TTL defaulted to 3600s; seven call sites rely
  on that default and none overrode it. An hour is enough for a single
  full-estate sweep, which finishes inside the window and so reuses any repeated
  lookups — but wrong for a batched sweep run from cron over
  hours or days, where every tick starts cold and re-fetches the same packages. A
  167-repo estate issues 6,387 lookups for 4,864 distinct package+version pairs,
  so 24% are repeats a cache can serve. That duplication is mostly *within*
  repositories rather than across them — 96% of distinct package+versions appear in
  exactly one repo, and the most widely shared appears in ten — so the saving comes
  from monorepos repeating declarations, not from an estate converging on common
  packages. The default is now **86400** (one day), overridable with
  `KOSPEX_URL_CACHE_SECONDS`. A day rather than a week because a cache hit means
  deps.dev was **not** contacted, so `dependency_data.last_checked` attests
  "evaluated" rather than "fetched" and the honest bound on advisory age is
  `last_checked + TTL`. An explicit `cache=` argument still wins, so a caller
  needing fresher data can ask.

- **`kospex_meta` removed from the schema definitions.** It was an abandoned
  first draft of `observations`, added 2024-07-27 and never executable: its
  `PRIMARY KEY` named columns the table did not declare, so running it raised
  `no such column: hash`. In 2.2 years it was never read, never written and never
  created in any database — `connect_or_create_kospex_db()` always omitted it.
  **No action needed:** no database has the table, and nothing referenced the
  constant. The practical effect is that `DB_CREATE_STATEMENTS` is now safe to
  iterate; all 18 statements execute.

- **`krunner osi` queries the database directly instead of copying the estate
  into RAM.** `load_dependency_memory_db()` copied `commit_files`,
  `file_metadata`, `repos` and `url_cache` into an in-memory database, and it ran
  *before* osi scoped to the requested repos — so `krunner osi <repo_id>` paid a
  whole-estate copy to look at one repo. Only two of the four tables were ever
  read: tracing the SQL gives 5 statements to `file_metadata`, 1 to `repos`, and
  zero to `commit_files` or `url_cache`. The copy carried no indexes either
  (`CREATE TABLE AS SELECT` does not reproduce the primary key), so every lookup
  was a full scan of RAM rather than a seek. On a 167-repo estate the read path
  goes **11.51s → 5.24s** from this change alone, and ~840MB of resident memory
  is no longer allocated. The other five `krunner` commands that build in-memory
  databases are untouched — they read `commits`/`commit_files` and genuinely use
  them.

- **`file_metadata` is now indexed on `(_repo_id, latest)` (migration `0007`).**
  Its only index was the primary key `(Provider, hash, _repo_id)`, led by the
  filename, so every repo-scoped query scanned the whole table — including the
  `UPDATE file_metadata SET LATEST = 0 WHERE _repo_id = ?` that runs on every
  sync. For a median-sized repo, `file_metadata(repo_id)` goes 25.11ms → 0.19ms
  at 131k rows and **8,506ms → 1.63ms at 8.05M rows**; the sync reset goes 294ms
  → 2.4ms at 2.04M rows. Combined with the change above, the osi read path over
  167 repos goes **11.51s → 0.40s**, returning the same 1081 dependency files.
  Cost: roughly 9% on bulk insert and 12.6% on the `file_metadata` table (8.5%
  on the real 2.0GB dev database). Estate-wide queries — `tech_landscape()` with
  no repo scope, `repos_with_tech()` — never constrain `_repo_id` and cannot use
  this index.

- **kweb's `/` and `/repos/` serve repeat loads from cache.** `/` goes from
  ~1.7s to ~0.01s, and a repeat `/repos/` load from ~7s to ~0.09s, on a
  1.1M-commit database. `/repos/` now caches its `repos()`, `developers()` and
  `active_devs()` queries, and shares entries with `/`. The first load after a
  sync, or after the hour-long expiry, still runs the full queries.
  See `changes/202610-kweb-summary-cache-and-threadpool.md`.

- **kweb route handlers run in FastAPI's threadpool.** They are plain `def`
  rather than `async def`, so a slow page no longer blocks other requests behind
  it: `/health` answers in ~2ms while a cold `/repos/` load is running.
  `GraphService` opens its SQLite connection per use rather than at import,
  because sqlite3 refuses a connection created on another thread.

- **`kweb --debug` watches only kweb's own `src/` directory for reloads.**
  Started from the repo root, it was checking about 4,900 `.py` files every
  0.25s, `.venv` and any worktrees included. That held the reloader at 36–67%
  CPU, and a pip upgrade or an edit in another worktree restarted kweb and
  emptied its cache. Templates still update without a restart.

- **kweb and `kospex_query` timings and debug output go to the log files, not
  stdout.** `@timer` results go to `kospex_query.log`, and kweb's page timings
  to `kweb2.log`. 22 leftover prints on request paths became debug or warning
  log lines, or were removed. Among the removed ones, `/orphans/` printed every
  repo's committer emails on each request. `krunner`'s `Start date:` and
  `Executing query:` lines now appear only at DEBUG level.

- **Repo and active-developer summaries read from an index instead of the
  `commits` table** (migration `0011`). On a 1.1M-commit database, `repos()`
  goes from 1.66s to 0.49s, `repos(org)` from 0.92s to 0.09s, and
  `active_devs()` from 1.02s to 0.08s. These back kweb's `/`, `/summary/` and
  `/repos/` pages, and the developer-stats rebuild at the end of every sync.
  See `changes/202610-sync-time-summary-stats.md`.

- **Developer tenure is calculated about 2.8x faster.** `days_between_datetimes()`
  parsed every timestamp with dateutil's general-purpose parser. It now tries
  `datetime.fromisoformat` first, and falls back to dateutil only for values that
  aren't ISO 8601. `developers()` on a 72,649-developer database goes from 3.96s
  to 1.43s, which speeds up every page and command that shows tenure. Results are
  unchanged: all 1,131,765 distinct stored timestamps parse identically both
  ways, including the two malformed shapes found in real data.
  See `changes/202610-sync-time-summary-stats.md`.

- **`developer_stats.first_commit` / `last_commit` are committer time, and
  author time moves to `first_authored` / `last_authored`.** They held author
  time while `commits_last_90_days`, and every web page, used committer time.
  Rebases, cherry-picks and applied patches keep the original author time, so
  about a quarter of (repo, author) pairs disagreed. `kospex stats` therefore
  shows committer dates from a repo's next sync onward, and rebased work shows
  later dates. Existing rows are rebuilt by `kospex rebuild developer-stats -all`
  (see *Upgrade notes*), and `last_authored IS NULL` marks a row that hasn't
  been rebuilt yet. `kospex key-person` is unchanged: it calculates tenure live
  from `commits`, by author time.

- **kweb's `/` and `/summary/` count statuses from `developer_stats` instead
  of scanning `commits`.** For the whole estate that's 0.19s instead of 1.81s
  warm (~5s cold), on 1.1M commits, with identical counts for every scope
  measured. There is no fallback: on a database upgraded from an earlier
  version, run `kospex rebuild developer-stats -all` first (see *Upgrade
  notes*). `kospex system-status` has a new "Summary stats coverage" section
  that reports any repo whose stats still need rebuilding.

- **Rebuilding a repo's developer stats is one transaction, and 17x faster.**
  sqlite-utils commits each write statement on its own unless a transaction is
  open, so `update_developer_stats()` committed, and synced to disk, once per
  developer. A failure part-way also left the repo with only some of its rows,
  because the old rows were deleted and committed first. It now deletes and
  re-inserts a repo's rows in one transaction. Rebuilding all 374 repos of a
  1.1M-commit database went from 63s to 3.0s (DefinitelyTyped: 11.9s to 0.3s),
  and every sync runs this step.

- **A tag is now checked against `panopticas.get_tags()`** rather than a
  character pattern. With the value bound (see *Fixed*), the check is no longer
  what keeps the tag out of the SQL text, so it checks something useful instead:
  that the tag exists. The comparison is **case-insensitive**, because SQLite's
  `LIKE` is itself ASCII case-insensitive — a case-sensitive gate would reject
  spellings that would have matched anyway — and because panopticas recases tags
  between releases (`eslint` became `ESLint` in 0.0.21, while 66 stored files
  keep the old spelling). The caller's spelling is passed through unchanged. The
  vocabulary is read per call rather than cached; it is a comprehension over
  panopticas' rule tables, measured at 0.03 ms.

  One known gap: `get_tags()` reports only the tags panopticas can *currently*
  emit, so a tag it has **renamed** is rejected like a typo. On live data that is
  `Claude Code` (7 files), now brand-level `Claude`, which reaches the same rows.
  Tracked as [#317](https://github.com/kospex/kospex/issues/317), pending
  `get_deprecated_tags()` upstream.

### Fixed

- **`/tech/{tech}` lost its entire DataTable to an out-of-range sort index.**
  `repos-tech.html` carried `order: [[4, "asc"]]` against a two-column table.
  DataTables 1.13.11's sort-flatten reads `aoColumns[i].sType` with no bounds
  check, so an index past the last column dereferences `undefined` and throws
  during init — costing the whole table: no search, no paging, no sorting, just
  every row dumped into the page. The listing now has Server / Org / Repo /
  # Files columns and orders on the count, which the query already returned and
  nothing rendered. A test renders the page and asserts the configured order
  index is within the table's column count rather than hard-coding it.

- **The 404 page discarded every route's own message.** `404.html` has had an
  error callout since it was written and nothing ever filled it: the handler
  dropped `exc.detail`, so a bad tag, an unknown repository and a mistyped path
  all rendered the identical "Oops! Page not found." The detail is now shown,
  which also revives the messages several routes already wrote ("Repository not
  in the kospex database: …", "Organisation not found"). A detail that only
  restates the heading — starlette's `Not Found`, the catch-all route's `Page
  not found` — is suppressed rather than repeated in a warning box below it.

- **`/summary/<org_key>` showed the estate-wide developer count next to the
  org's repo count** (e.g. 3 repos and 72,649 developers). kweb cached the
  developer list under one fixed key, so whichever scope loaded first was served
  to every scope. The scope is now part of the cache key. Cached entries also
  expire after an hour, because statuses and "days ago" are relative to now.
  `last_sync` values are compared as times rather than strings, so a sync
  recorded in a different UTC offset still invalidates the cache.

- **`/summary/<base64 email>` returned a 500.** The summary route decodes a
  base64 id to a developer's email, but its queries take no email, so the page
  always failed. Nothing links to it, and a summary is per repo, org or server,
  so it now returns a 404 that points to `/developers/`.

- **Key person `tenure` was about 3% too high.** It divided the days between an
  author's first and last commit by 354 rather than 365, so a year of commits
  showed as `1.031`. Every other years figure in kospex already used 365. It
  affects `kospex key-person` and the web key person page. Nothing is stored, so
  the next run shows the corrected value.

- **The package check page returned a 500 for a file it can't read.**
  Uploading a file whose name kospex doesn't recognise (`req.txt`,
  `dev-requirements.txt`, `Pipfile`), or one its parser can't read (invalid
  JSON), failed with `'NoneType' object is not iterable`. An unrecognised name
  is now a 400 and an unreadable file a 422, each with a message saying which.
  The page also showed every failure as `HTTP 500: Internal Server Error`
  because its error handler discarded the server's message; it now shows it.
  An unexpected error no longer sends its exception text to the browser
  (CWE-209).

- **`kospex sca -json` printed invalid JSON for a repo with an unparseable
  remote** ([#277](https://github.com/kospex/kospex/issues/277)). When
  `origin` was something the remote-URL parser can't read, such as a clone of a
  local path, `KospexGit.set_remote_url()` printed
  `WARNING: Failed specific parsing of remote URL` to **stdout**, ahead of the
  JSON array, so `json.load` / `jq` failed even with stderr discarded. The
  warning now goes to stderr and the `kospex_git` log, and names the URL with
  any embedded `user:password@` removed, so a token in a remote is not written
  to either (CWE-532).

- **An un-enriched dependency row counted as vulnerable**
  ([#258](https://github.com/kospex/kospex/issues/258)).
  `dependency_data.advisories` and `versions_behind` are `INTEGER` columns, and
  every record template seeded them with `''`. SQLite's type ordering sorts TEXT
  above every INTEGER regardless of content, so `'' > 0` is **true**: a package
  parsed from a manifest but never enriched matched `WHERE advisories > 0` — the
  predicate meaning "has a security advisory" — while being in none of `> 0`,
  `= 0` or `IS NULL`, the three buckets a reader would treat as exhaustive.

  The two layers then disagreed about the same row. SQL called it vulnerable,
  while the web UI's `item.get("advisories") or 0` coalesced the falsy `''` to 0
  and rendered it clean. Neither was right; the honest answer is unknown.

  `save_dependencies()` already carried a guard whose comment stated the intent
  exactly — *"None, not 0 — 'we did not ask' is not 'we asked and found none'"* —
  and it could never fire, because `setdefault` only fills a **missing** key and
  the templates always supplied one. All six copies of the record template now
  use `None`, and the save path coerces `''` away for any future caller that
  reintroduces it. A measured `0` still means "we asked and found none" and is
  left alone.

  **Existing rows do not self-heal.** A re-save supersedes rather than deletes,
  so most affected rows are at `latest = 0`, where no reporting query looks: on a
  several-hundred-repository estate 1,968 rows carried `''` and 1,962 of them
  were superseded, leaving 6 of 3,537 current reported-vulnerable rows wrong. The
  same estate reports 35% inflation if you drop the `latest = 1` filter, because
  that counts superseded history. Clearing them is a hand-run data change — see
  *Clearing unknown advisory counts* in `docs/refreshing-data.md`.

- **`osi_runs.started_at` recorded when a repository finished, not when it
  started** ([#259](https://github.com/kospex/kospex/issues/259)). The column was
  declared "UTC, when this repository began" and held the opposite:
  `record_repo_run()` defaulted it to now, and its only caller runs after
  extraction, enrichment, save and the outcome record are all done. On a
  whole-estate run the earliest `started_at` was 14m34s after the run's own
  "starting" log line, and that row's `duration_ms` was 874,159ms — exactly
  14m34s. Every row's start was its finish.

  `_process_repo` now stamps a wall-clock start alongside the existing monotonic
  one and passes it through, and **`started_at` no longer defaults to now** — a
  caller that does not know the start writes NULL, meaning unknown, rather than a
  confident wrong value. That default was the whole defect.

  Migration `0010` adds `finished_at`, because neither end of the window can be
  derived from the other: `duration_ms` comes from `time.monotonic()`, which does
  not advance while the machine is asleep, so `finished_at - duration_ms` is not
  the start and `started_at + duration_ms` is not the finish. On the run above,
  1h51m of a 5h34m wall clock was system sleep. One end plus a duration measures
  cost; two ends measure occupancy, and their difference is time the process was
  not running — otherwise recoverable only from operating-system power logs that
  rotate away. `ORDER BY started_at` also returned completion order, which is
  identical for a serial run and wrong as soon as anything is concurrent.

- **`kospex deps -file` crashed on any manifest with an unresolved package**
  ([#264](https://github.com/kospex/kospex/issues/264)). Since #106 an unresolved
  deps.dev lookup — an unpinned requirement, a range, an unknown package — has
  `versions_behind = None`, meaning "could not tell", and the summary compared it
  with `> 2`. Most real `requirements.txt` files hit it. The summary now reports
  `Resolved` and `Unresolved` counts, and takes the `Compliant` / `Non Compliant`
  percentages **over resolved packages only**, labelled `(of resolved)`, omitting
  them when nothing resolved. Previously an unresolved package could not be
  counted at all; counting it as compliant would have reported a file full of
  unpinned packages as nearly 100% compliant. What compliance should mean is
  left to #265. An unsupported or unparseable file also crashed the summary
  (`len(None)`); it now exits 1 after `assess()` has said why.

- **A package removed from a manifest stayed current after `kospex sca -save`**
  ([#151](https://github.com/kospex/kospex/issues/151)). `assess()` upserted
  rows at `latest=1` without demoting the ones they superseded, so a removed or
  renamed package was still reported as a current dependency. It now writes
  through `save_dependencies()`, the writer `krunner osi` uses, which demotes the
  whole file in the same transaction and stamps `source` (`kospex sca`). A
  whole-file demote is safe because extraction is always complete — `-scope`
  filters only what is displayed.

- **A file inside a linked git worktree or a submodule was attributed to the
  enclosing repository.** `find_git_base()` recognised only a `.git`
  *directory*; in a worktree or submodule `.git` is a file, so the walk carried
  on up to the outer checkout and `assess()` stamped rows with that checkout's
  repo id and HEAD. It now accepts either.

- **A `package.json` or `package-lock.json` beginning with a UTF-8 byte order
  mark was reported as unreadable, though npm reads it.** A BOM is what a
  Windows editor writes and is never content: verified against npm 11,
  `npm pkg get name` returns the name from a BOM-prefixed `package.json` and
  `npm ls --package-lock-only` resolves the locked version from a BOM-prefixed
  lockfile. Both are now read with `utf-8-sig`, which consumes a BOM when
  present and is identical to `utf-8` when it is not.

  Found by listing every file that reported `parse_error` after the fail-open
  fix below and reading them one at a time — eight of the nine were test
  fixtures the upstream projects deliberately committed as malformed, and the
  ninth was this. The contract did not cause the bug; it made it visible,
  because the file previously failed open as `empty`.

  Two formats keep refusing a BOM, because their own tooling does and the file
  genuinely cannot be built: `pyproject.toml`, where `pip install .` dies at
  `tomllib.loads`, and `go.mod`, whose parser has no BOM handling and whose
  `ModulePath` tests a `module` prefix that a BOM defeats. Both now **name the
  BOM** in the error. The `go.mod` check runs before the `module` gate, which
  had been reporting "no `module` directive, so not a go.mod" about a file
  whose first directive is `module` — the right outcome with a message that
  sent the reader after the wrong defect. `pnpm-lock.yaml` and `*.csproj`
  already tolerated a BOM, as the YAML and XML specs permit one, and
  `requirements.txt` has since the UTF-16 fix; all three now have regression
  tests. UTF-16 stays refused, as npm refuses it too.

- **A multi-document `pnpm-lock.yaml` read as zero dependencies.** When a
  project pins pnpm itself through `packageManagerDependencies`, pnpm writes
  the closure of the pnpm binary as one YAML document and the project's own
  closure as a second. `yaml.safe_load` accepts exactly one document and
  raises `ComposerError` on the stream, so the whole file produced nothing —
  and, before the fail-open fix below, was reported as `empty`. On a
  development estate **six lockfiles across three repositories held 7,337
  package entries between them**, all invisible; one was a 3,652-entry closure
  for a single repository.

  Read with `safe_load_all` and extracted **per document**, because
  classification is a per-document fact: pooling the stream's importers would
  resolve a direct dependency of the second document against the first
  document's importers, which do not mention it. Every document is validated
  before any is extracted, so an unusable second document cannot return the
  first one's packages as if the file had been read in full. Verified through
  the production extraction loop: one affected repository went from 27 rows to
  700, another from 6,466 to 11,022.

  **Re-run `krunner osi` to pick these up** — the rows do not exist until a
  scan writes them.

- **A manifest kospex could not read was recorded as one declaring nothing
  (CWE-392).** `classify_outcome` ends `return EXTRACTED if row_count else
  EMPTY`, and `parse_error` is reachable only when the parser **raises** —
  so raising is the only error channel an extractor has. Four parsers caught
  their own exceptions and returned `[]`, which arrives as `row_count == 0`
  with no error and is stored as the outcome `empty`, whose documented meaning
  is "parser ran, produced nothing, genuinely declares none". An unreadable
  `pnpm-lock.yaml`, `go.mod`, `.csproj` or `pyproject.toml` therefore made its
  repository look clean. Manifests come from cloned third-party repositories,
  so the input is attacker-influenced.

  Sharpest case: the `.csproj` DOCTYPE guard (CWE-776, uncontrolled entity
  expansion) refused a hostile file correctly and then returned `[]`, so **the
  security control's own outcome was indistinguishable from a clean scan**.

  All four now raise `UnreadableManifest`, and both scan paths already turn
  that into a `parse_error` against the one file. `[]` is kept only for a file
  that was read and genuinely declares nothing — a valid `go.mod` with no
  `require` (42 of 188 on a real estate), an empty `<Project></Project>` (4 of
  9), a pnpm lockfile whose only importer is empty. An unrecognised pnpm
  `lockfileVersion` now raises rather than reporting `empty`, which matters
  because v10 is released and the parser reads 5, 6 and 9.

  Two gates were added where a format had none, each verified against every
  such file on a real estate before being added: a `go.mod` must declare
  `module` (188 of 188 do), and a `.csproj` must have a `<Project>` root (9 of
  9 do). `.csproj` `PackageReference` lookup is now namespace-agnostic, so the
  root gate does not open a fresh silent-empty path for a legal
  namespace-qualified project file.

  The contract is now **driven from the extractor registry** — a test resolves
  every registered parser and asserts none returns a value for a path it
  cannot read. That test is what found the `pyproject.toml` case, which no
  one had looked for. Of 357 real manifests parsed before and after,
  **349 are byte-identical**; no schema change and no stored data rewritten.

  The `pyproject.toml` change **reverses
  [#97](https://github.com/kospex/kospex/issues/97)**, where the swallow was
  added because a malformed TOML fixture aborted an entire `krunner osi` run.
  Both scan paths have since gained broad per-file guards, so the parser no
  longer has to swallow anything for the batch to survive; the extraction loop
  was re-run over that same repository to confirm it completes, with the
  malformed file as the one `parse_error`. #97's other half — skipping a
  single invalid requirement *string* inside a file that was read — is
  unchanged.

- **`peerDependencies` were recorded as `direct`, and extras as nothing at all.**
  Two scan paths write `package_use`, and each kept its own copy of the
  `requirements_type -> package_use` mapping. The copies agreed on every value
  they both mapped and diverged on the one neither did: `parse_package_json`
  emits `peer` and `optional` and `parse_pyproject_file` emits `optional`, none
  of which had an entry, so the **fallback** decided what was stored --
  `direct` on the `sca` side, `""` on the `osi` side, for the same file. On a
  populated database **497 rows** carried `package_use = ''` (185 from
  `package.json`, 312 from `pyproject.toml`), and `kospex sca` recorded peer
  dependencies as `direct`, which asserts the opposite of what a
  `peerDependency` declares -- that the consumer supplies it, not this package.
  `PACKAGE_USE_PEER` and `PACKAGE_USE_OPTIONAL` existed in `PACKAGE_USE_VALUES`
  and were unreachable.

  There is now **one** mapping, `KospexSchema.REQ_TO_PACKAGE_USE`, imported by
  both paths as the same object rather than copied -- the old comment asking the
  two tables to "mirror" each other was a request, not a mechanism. An unmapped
  value now stores **NULL**, following migration `0009`'s rule that NULL means
  *unknown*: `direct` claimed the manifest said something it did not, and `""`
  is indistinguishable from a parser that produced no value, which is how this
  stayed invisible. A contract test reads the parser sources and fails if any
  parser emits a `requirements_type` with no mapping, because the original
  defect was a *missing* mapping and nothing failed while it was missing.

  **Existing rows keep their old values until the estate is re-scanned.**
  `package_use` is currently written by both scan paths and read by none, so
  this corrects stored data rather than anything displayed.

- **A UTF-16 `requirements.txt` lost its first dependency.**
  `detect_encoding` inspects the leading bytes for a byte-order mark and returns
  an encoding. For UTF-8 it returned `utf-8-sig`, which consumes the BOM; for
  UTF-16 it returned `utf-16-le` / `utf-16-be`, which do **not**, so the mark
  survived decoding and the first declaration became
  `"\ufeffrequests==2.31.0"` — not a valid PEP 508 requirement, and dropped.
  The function existed to handle BOMs and got two of its three cases wrong. Now
  returns bare `utf-16`, which reads the mark, picks the byte order from it, and
  consumes it. Only the first line was affected, which is why it was quiet.

- **A malformed `pyproject.toml` invented dependencies that do not exist.**
  PEP 621 declares `dependencies` and each `optional-dependencies` group as
  arrays. A string is also iterable, so `dependencies = "requests"` was iterated
  *character by character* and produced eight rows named `r`, `e`, `q`, `u`,
  `e`, `s`, `t`, `s` — written to `dependency_data` and looked up on deps.dev.

  Not a silent miss but fabrication: `e`, `q`, `u`, `s`, `t` and `p` are all
  real PyPI packages, so a malformed manifest made kospex report a repository as
  depending on packages it has nothing to do with, with those packages' real
  advisories attached. `package_name` is part of the primary key, so the rows
  persisted. A TOML table is now rejected as well — iterating one yields its
  keys, which happened to give the right answer and hid the shape of the file.
  Both now raise, which the scan paths record as a `parse_error`.

- **A `package.json` whose top level was not a JSON object reported no
  dependencies.** A file containing a JSON array or string returned zero records
  rather than raising, because `"dependencies" in ["x"]` is a legitimate
  membership test that answers `False`; a file containing a number raised
  `TypeError`. All three are valid JSON, so the load could not catch them, and
  npm rejects such a file outright — so zero records read as "this repository
  declares no npm dependencies" for a file kospex could not parse. It now raises,
  which both scan paths record as a `parse_error` outcome.

- **`pyproject.toml` extras group names were read and discarded.**
  `for group, deps in optional.items()` never used `group`, so every entry under
  `[project.optional-dependencies]` produced an identical row -- 129 distinct
  group names across 432 declared dependencies in one estate collapsed to one
  value. Both manifest parsers now populate `declared_scope` (migration `0009`)
  with the raw section name in the file format's own vocabulary:
  `dependencies` / `devDependencies` / `peerDependencies` /
  `optionalDependencies` for npm, and the extras group name for Python.

  A `dev` extras group is still recorded as `optional`, deliberately. PEP 621
  extras mean "installed only when requested", which is not npm's
  `devDependencies`, and `check` / `cover` / `type` would be guesses. The name
  is stored as evidence so the classification is a later query, not a re-scan.

- **`kospex sca` recorded no advisory data for pnpm transitive dependencies.** One
  condition in `_enrich_dependency_records` skipped deps.dev entirely when a
  `pnpm-lock.yaml` entry was neither `direct` nor `dev`. On a real repository that
  left **1991 of 2079 packages (96%)** with no `advisories` and no
  `versions_behind` — concentrated in the layer where supply-chain compromise
  actually lands, since transitives are where malware hides precisely because
  nobody inspects them. It was also an `osi`/`sca` divergence: `krunner osi` never
  skipped, so the same manifest produced different advisory data depending on which
  tool read it. The skip is removed; every entry is looked up, and transitives stay
  labelled `transitive` so a consumer can still tell a declared dependency from one
  pulled in beneath it. The cost that motivated the skip is handled where it
  belongs rather than by not looking — `depsdev_record` already short-circuits a
  version it cannot resolve, so a `workspace:*` entry still costs no round trip.

- **Stale advisory counts survived an un-enriched re-save, under a fresh
  `last_checked`.** `save_dependencies()` never calls deps.dev, so it resets
  `resolved_version` to `""` for a caller that did not enrich — otherwise a
  resolved version from a lookup that did not happen this time would sit under a
  freshly advanced timestamp. `advisories` and `versions_behind` were not reset
  the same way, so the *previous* run's counts carried over instead, which a
  reader cannot tell apart from counts confirmed a moment ago. Not reachable
  through `krunner osi`, whose only call site enriches immediately before
  saving; it becomes reachable the moment extraction and enrichment are
  decoupled, such as a batched run that parses manifests estate-wide but
  enriches only the current batch. Both columns are now reset to `NULL` — not
  `0`, since "we did not ask" is not "we asked and found none".

- **A repo kospex has never synced reported as having no developers.**
  `kospex developers -repo .` on an unsynced repository printed *"No active
  developers found in the kospex DB"* and exited 0 — byte-identical to a synced
  repository that is genuinely dormant. The reported case had 137 commits, the
  most recent that week. For a tool whose purpose is identifying unmaintained
  code, a false "unmaintained" is the most damaging answer available, and the
  wrong reading is the natural one. `developers`, `tech-landscape` and `hotspot`
  now say which situation it is and **exit 1**, so scripted callers can branch.
  `tech-landscape` previously rendered an empty table with no message at all.
  Three states are now distinguished: not in the database, in the database with
  no commits recorded (an incomplete sync), and genuinely dormant.

- **Sync suggestions named a command that does not exist, and then the wrong
  one.** `hotspot`'s out-of-sync message said to run `kospex sync <path>` — that
  command is commented out and parked (#123), so following it produced a usage
  error. The suggestion now matches the situation, since the three real
  commands do different things: `kospex sync-directory <path>` syncs what is on
  disk with no network, `kgit sync <url>` clones **and** syncs, and `kgit pull
  <repo_id>` refreshes a clone kospex **already knows about**. A repo absent
  from the database is told to `sync-directory` (`kgit pull` cannot help — it
  only refreshes known repos); a repo that is known but stale is told to `kgit
  pull`, with `sync-directory` offered as the no-network alternative.

- **`/dependencies/` and `/osi/` returned every row when the URL segment was a
  base64 author email.** Both hand-rolled the scope cascade, and the fallback
  branch printed an error then fell through with no `WHERE` clause, so the query
  ran unscoped — 852 rows on a 111-repo database, identical to no scope at all.
  A scope the query cannot honour is now refused, and the routes return **400**
  rather than rendering the whole table. "No scope requested" still means all
  scope, which `krunner` relies on.

- **`/collab/` rendered an empty table for an id that was never valid.** The id
  was passed straight to the query with no validation, so an unparseable id and
  a repository with no collaborators looked identical. It now returns **404**,
  with different messages for "not a repo_id" and "not in the kospex database".

- **Web routes converted their own `4xx` into a `500`.** A route raising
  `HTTPException` inside a `try` whose `except Exception` maps everything to a
  500 reported its own client error as a server error — `HTTPException` is an
  `Exception`. `/file-collab/` was doing this in production: its deliberate
  "file_path parameter is required" 400 reached clients as a 500. **All 42
  handlers that convert to a 500 now re-raise `HTTPException` first.** Two
  handlers that *recover* rather than convert — the 404 template fallback and
  the supply-chain search form — are deliberately left alone, since re-raising
  there would turn a handled error into a propagated one.

- **`pom.xml` was reported as `unclassified` rather than `unsupported`
  ([#221](https://github.com/kospex/kospex/issues/221)).** It had no extractor
  registry entry, so a Maven manifest looked like a file kospex had never heard
  of instead of one it recognises but cannot yet read. It is now registered as
  a `maven` package manifest with no parser, alongside `build.gradle`. Nothing
  is extracted from it yet — this only moves it into the parser backlog that
  `unsupported` is meant to count.

- **7 of the tags in use could not be queried
  ([#291](https://github.com/kospex/kospex/issues/291)).** `where_tag()`
  validated the tag against `^[a-zA-Z-]+$` and raised `ValueError` for anything
  else, so `.NET`, `ASP.NET`, `Azure DevOps`, `C#`, `Claude Code`,
  `Visual Studio` and `llms.txt` — 7 of the 63 distinct tags in a live database
  — were rejected on a `.`, a `#` or a space. `krunner devs-by-tag -tag "C#"`
  raised rather than returning its developers. **The tag is now a bind
  parameter**, so every tag in the data is queryable. The pattern escapes `%`,
  `_` and `\` and the clause declares `ESCAPE`, so a tag containing a LIKE
  wildcard matches itself and not its neighbours — a tag `A_B` would otherwise
  have matched `AxB`.

### Security

- **kweb's web security setup is simplified for running on localhost.** kweb
  listens on 127.0.0.1 and its pages only call kweb itself, so it no longer
  sends CORS headers. The previous `Access-Control-Allow-Origin: *` allowed
  other websites to read kweb's responses, and kweb never needed it.

  kweb also now checks the `Host` header and answers only to `127.0.0.1` and
  `localhost` (any port), returning `400 Invalid host header` otherwise
  (CWE-346). Binding to 127.0.0.1 limits who can connect, and this adds a
  check on the name a request uses. That stops a website reaching kweb by
  pointing its own hostname at 127.0.0.1 (DNS rebinding).

  To reach kweb by another name or IP, list them in `KOSPEX_WEB_ALLOWED_HOSTS`
  as comma-separated values, set in the environment or in `kospex.env`. This
  applies from another machine, through a reverse proxy that forwards the
  original `Host`, or from another container by its Compose service name.
  Wildcards take the form `*.example.com`. A malformed pattern is skipped with
  a warning, and `*` turns the check off and logs that it has. In Docker,
  browsing to a published port on `localhost` needs no setting. Publish it as
  `-p 127.0.0.1:8000:8000`, because a plain `-p 8000:8000` exposes kweb on
  every interface of the host. `http://[::1]:8000` is refused; use `localhost`.

- **Values from git metadata are printed literally, not parsed as console
  markup** (CWE-150). The CLI's rich consoles parsed every string they printed,
  including table cells and titles, as markup. That covered author emails,
  remote URLs and `repo_id`s, which whoever commits to or names a repo
  controls, and git accepts brackets in all of them. An email such as
  `a[/]@example.com` aborted the command with `MarkupError`; `[link=...]`
  rendered a terminal hyperlink to a different target; `[conceal]` hid the
  value. The `kgit`, `kospex` and `krunner` consoles, and `print_table()`'s
  piped output, now have markup disabled. Messages that were styled with markup
  keep their styling.

- **`where_tag()` formatted the tag into the SQL text rather than binding it
  (CWE-89).** The clause was built as `f"tech_type LIKE '%|{tag}|%'"`, placing a
  caller-supplied value inside a quoted SQL literal, with an `^[a-zA-Z-]+$`
  input filter on the line above as the only control. That filter held — letters
  and a dash cannot close the quote — and the two call sites are both local
  `krunner` arguments, with no web route reaching the function, so no released
  version was exploitable. It is fixed anyway, because an input filter should
  not be the thing standing between a value and the statement: the tag is now
  bound and the format check is a plain non-empty-string check. See *Fixed*
  above for the behaviour change this also resolves.

## 0.1.0 - 2026-09-11

### Upgrade notes

**Reported numbers change in this release, in ten ways.** Anything already
showing kospex output — dashboards, screenshots, exported reports — will disagree
with a post-upgrade run. None of this is a regression; the earlier figures were
wrong or incomplete.

1. **Per-author commit counts drop, substantially for maintainers.** Merge
   commits are no longer counted as authorship. 12.3% of commits on a 109-repo
   estate are merges, and the share reaches 96.3% for some authors — one
   `pallets/click` maintainer moves from 876 commits to 326 authored plus 550
   merges. `% commits` is computed on the authorship total, so the denominator
   shrinks too: **a developer who never merges can see their percentage rise
   while their own count is unchanged.** This is the largest mover in the
   release and the one most likely to be read as a regression.
2. **"Last commit" dates render in UTC** instead of the committer's local offset.
   Same instant, different presentation. Additionally, 7 of 109 repos in a
   109-repo estate reported the *wrong* last commit and now report the right one.
3. **`commit_files` gains rows for content introduced by merges.** Repos whose
   history contains conflict resolutions get file rows that never existed before
   (0.6%–8.5% of rows on the repos measured; **0** on repos with clean merges).
4. **`commits.parents` is populated for newly-synced commits only.** Existing
   rows stay NULL. Treat NULL as *unknown*, not as "not a merge".
5. **Go repos report more dependencies.** Transitive (`// indirect`) modules are
   now recorded where they were previously discarded, and repos whose `go.mod`
   uses single-line `require` directives gain dependencies that were never parsed
   at all — such a repo may have reported **zero** Go dependencies before. Filter
   on `package_use = 'direct'` to compare like with like against an earlier run.
6. **`krunner osi` reports Go and .NET dependencies for the first time, and Go
   rows change `package_type`.** `osi` previously skipped `go.mod` and `*.csproj`
   entirely — on a 109-repo estate that is **175 rows where there were none**
   (168 Go, 7 NuGet). Separately, Go rows now carry `package_type = "go"` rather
   than `"Go module"`; that column is part of the `dependency_data` primary key,
   so new rows do not collide with existing ones and an `osi` run demotes the old
   ones. Anything filtering on `package_type = 'Go module'` needs updating. Two
   smaller shifts come with it: `requirements.py` / `.rst` / `.lock` are no longer
   parsed as manifests (they never were manifests), and `requirements-wheel-*.txt`
   files now are.
7. **npm projects report more dependencies from `kospex sca` / `deps`, and npm
   `package_version` changes for caret/tilde ranges.** `devDependencies` are now
   always extracted and tagged `package_use = 'dev'` — `-dev` controls only what
   the printed table shows, not what is recorded — so npm counts rise for anyone
   who was not passing the flag. Filter on `package_use = 'direct'` to compare
   like with like. Separately, `sca`/`deps` stored `express` as `4.18.0` where the
   manifest declared `^4.18.0` and `krunner osi` stored the declared text; both
   now keep the declared text, so the same dependency scanned either way is one
   row rather than two. `package_version` is in the primary key, so previously
   written rows do not collide and are demoted by the next `osi` run. Finally,
   `requirements.txt` and `pyproject.toml` rows gain `package_use = 'direct'`
   where they previously stored NULL.
8. **Python requirements rows show their operator.** `requirements.txt` was the
   only parser that split the operator out of `package_version`, so `flask>=2.0`
   stored `2.0` and looked pinned. It now stores `>=2.0`, matching
   `pyproject.toml`, `package.json`, `go.mod` and `.csproj`. About 317 rows
   change; `package_version` is in the primary key, so the old rows are
   superseded rather than updated and demoted by the next `krunner osi` run.
   Anything reading that column verbatim will show the operator — which is
   accurate, and what `version_kind` now lets you filter on instead. A
   declaration written with spaces around the operator (`tox ~= 4.4`) has them
   removed, so it stores the same `~=4.4` as `tox~=4.4` and as the
   `pyproject.toml` rendering of the same requirement — one constraint is one
   value, which matters because `package_version` is part of the primary key.
   The exception is a **compound** range (`packaging >=23.0, <24.3`), which
   keeps its declared text and so can still differ from the `pyproject.toml`
   form; the author's ordering carries information that normalising discards.
   `version_kind` and `version_operator` agree either way.

9. **Azure DevOps `repo_id`s change, and become fewer per repository.** The
   organisation and project were joined with a hyphen — `dev.azure.com~myorg-MyProject~MyRepo`.
   Hyphens are legal in ADO organisation names, so
   `my-org/Project` and `my/org-Project` produced the **same** id and merged two
   different repositories. They are now encoded as a hierarchy,
   `dev.azure.com~myorg~~MyProject~MyRepo`, using the same `~~` convention as a
   GitLab subgroup; `/` cannot appear in an ADO organisation, project or repo
   name, so it cannot collide. Separately, ADO's SSH URL
   (`git@ssh.dev.azure.com:v3/...`) and collection URLs
   (`.../DefaultCollection/...`) were not recognised as ADO at all, so a single
   repository could hold **five** different ids depending on which clone URL was
   used; it now holds two, differing only by legacy `*.visualstudio.com` versus
   `dev.azure.com`, which are deliberately kept distinct. Any ADO repository
   already synced needs re-syncing to pick up the new id — see the re-sync
   procedure below. Verified against the live database: **0 of 111** repos are
   affected, all being `github.com`.

10. **`repo_id` is now lowercased, and so are `_git_owner` / `_git_repo`.**
   Providers treat an owner and repository name as case-insensitive for
   uniqueness, so `github.com/Kospex/Kospex` and `github.com/kospex/kospex` are
   one repository — but kospex minted two ids for them, splitting commit history
   and double-counting the org. The columns are lowercased with the id because
   they are written from the parsed clone URL rather than derived from it, and
   the org-scoped queries bind `_git_owner` from a split `org_key`; if the two
   disagree on case, every org lookup starting from a `repo_id` silently returns
   nothing. **Existing rows are not changed** — there is no migration, because
   two ids that collapse to one need a decision about which row to keep. The
   check-and-normalise SQL is documented at
   **[Refreshing data → Normalising repo_id case](https://docs.kospex.io/refreshing-data#normalising-repo_id-case)**.
   Measured on a 111-repo estate: 14 repos affected, no collisions. Display
   casing is lost — `_git_owner` held the provider's canonical form and no
   longer does.

**None of the fixes backfill.** Commit sync is incremental (`--since` the last
recorded commit), so existing rows keep their old values until a repo is dropped
and re-synced. `kreaper delete-repo -repo_id <id> -yes` clears every table
carrying a `_repo_id`, including `repos`, which resets the sync provenance so the
next sync walks full history, then re-sync with `kospex sync-directory <path>`.
Use `-dry-run` first, and back up `~/kospex/kospex.db` before starting.

Full procedure, including the query for which repos are stale and the one thing
a re-sync does **not** fix: **[Refreshing data → Upgrading to
0.1.0](https://docs.kospex.io/refreshing-data#upgrading-to-010-re-syncing-after-the-ingest-fixes)**.

### Added

- **Dependency constraints are now recorded.** Four columns on
  `dependency_data` (migration `0006`): `version_kind` classifies how a
  dependency is constrained (pinned / commit / caret / tilde / gte / bounded /
  excluded / latest / workspace / link / catalog / alias / patch / none),
  `version_operator` keeps the raw declared operator, `resolved_version`
  records the version deps.dev was actually asked about, and `last_checked`
  records when. Previously the classification was computed and discarded, so
  "which of our dependencies float?" could not be asked of the database, and an
  advisory count could not be read without knowing which version it referred to
  or how old it was. `pinned` means exactly one version, nothing can drift —
  a statement about what a declaration permits, not what it looks like, so
  `1.x`, `==1.*` and `1.2.3 - 2.3.4` are `bounded` despite starting with a
  digit, and `!=21.1.0` is `excluded` because it permits every version except
  one. `tilde` is deliberately separate from `caret` — `~29.0.0` permits patch
  drift where `^4.18.0` permits minor and patch — and `commit` is separate
  from `pinned`, since a Go pseudo-version points at a commit with no
  published release to match against. Columns are NULL on existing rows
  until re-sync; a staleness indicator must treat NULL as "never checked", not
  "checked long ago". See `changes/202609-version-constraint-column.md`.

- **Every kospex, kgit, krunner and kreaper command now warns when the database
  is behind.** A banner on stderr reporting the pending count and
  `kospex upgrade-db -apply`. It is called from each Click group callback rather
  than from the database connect, so it appears only for subcommands that
  actually run — not on `--help` or shell tab-completion, which never reach the
  callback. `kospex --quiet` suppresses it. Nothing is blocked and no exit code
  changes: on a behind database the affected commands still fail with their own
  errors, and the banner is what connects those errors to the cause. stdout is
  untouched, so piped output such as `kospex list-repos -out file.csv` is safe.
  See `changes/202608-migrations-on-clean-install.md`.
- **AI coding agent files are now tagged in `file_metadata`.** Bumped
  `panopticas==0.0.16` → `0.0.17`, which detects the artifacts of 20 AI coding
  agent products via 60 path-based rules. Every recognised file gains three
  tags in `tech_type`: `AI`, the product brand, and the kind of artifact it is —
  so `CLAUDE.md` stores as `|AI|Claude|instructions|` and
  `.cursor/rules/style.mdc` as `|AI|Cursor|rules|`. Products are brand-level
  (`Claude` covers both Claude Code and Claude Desktop; `Gemini` covers the CLI
  and Code Assist), with pseudo-products `Agents`, `MCP` and `llms.txt` for
  vendor-neutral files like `AGENTS.md` and `.mcp.json`. Detection is
  path-based only — panopticas never opens a file to decide this.

  No kospex code change was needed: `kospex_git.py` already calls
  `get_filename_metatypes()`, and the existing `tech_type LIKE '%|tag|%'` query
  in `kospex_query.py` reaches the new tags unchanged. `tech_type LIKE '%|AI|%'`
  returns every AI file in a repo; substituting a product name narrows to one
  tool. Detected products: Claude, Copilot, Cursor, Gemini, Codex, Windsurf,
  Aider, Cline, Roo Code, Continue, Amazon Q, Junie, Goose, Augment, OpenHands,
  Kilo Code, Trae, plus `Agents`, `MCP` and `llms.txt`. See
  `changes/202608-panopticas-ai-tags.md`.

- **Error tracking by type for krunner scans.** New `krunner_utils.RunErrors`
  collects per-repo failures during a scan, logs each at ERROR level to
  `~/kospex/logs/krunner.log`, echoes it to the console, and prints a
  count-by-type summary table at the end of the run (nothing prints when the run
  is clean). Failures are tagged with kospex-level names — `MISSING_CLONE`,
  `GIT_ERROR` — rather than Python exception classes, so both the summary and the
  log read in kospex terms. Wired into `krunner branches`; the other repo-looping
  commands can adopt it as they're touched.
- **`krunner branches -strict`** exits non-zero if any repo errored, for CI and
  cron jobs that need failures to surface without parsing output. The default
  stays exit 0 so existing scripts are unaffected.
- **Repo page links to its dependencies.** `/repo/{repo_id}` gains a
  **Dependencies** link, placed first in the Quick Links bar ahead of Tech
  Landscape. The `/dependencies/{repo_id}` route already existed but nothing
  linked to it, so reaching a repo's dependency list meant typing the URL.

- **Content a merge introduced is now recorded.** `git log --numstat` reports no
  files for a merge, which is correct — a merge that only combines branches
  authored nothing, and attributing files to it double-counts work already
  credited to the branch commits. But it also hid an *evil merge* (git's own
  glossary term): a conflict resolution, or a file added while merging, exists
  in no parent and landed nowhere. Those rows now appear in `commit_files`.
  Clean merges still contribute nothing, and there is a test pinning that.
  Additions and deletions are counted against the closest parent rather than the
  first, which isolates what the merger actually typed — first-parent counts
  include the branch's own work and inflate merge churn 2.7x on some repos.
  Closes #121. See `changes/202608-merge-content-and-commit-delimiter.md`.
- **`commits.parents` is now populated.** The column has been declared since the
  Mergestat-derived schema and never written — 0 of 254,997 rows. It holds a
  count, so merge detection is `parents > 1`; never `== 2`, since octopus merges
  are real (nixpkgs has one with 16 parents). No migration: the column already
  existed. Existing rows stay NULL until a repo is re-synced, so consumers must
  read NULL as unknown rather than as "not a merge".
- **`kreaper delete-repo -dry-run`** reports the row counts per table and deletes
  nothing, so a destructive operation can be inspected first. It does not require
  `-yes`: the dry run writes nothing, and demanding the confirmation flag to see
  a preview only trains people to type it. Counts come from
  `Kospex.repo_id_row_counts()`, which walks the same table list the delete does,
  so the preview cannot drift from the deletion. See
  `changes/202608-kreaper-dry-run.md`.

- **A `merges` column in key-person output**, in the CLI table, the web table at
  `/key_person/{repo_id}`, and `krunner`. Merging is evidence of knowledge in its
  own right — the merger read and accepted those changes — so the count is
  surfaced rather than discarded. It makes visible the developer with few commits
  who integrates most of a subsystem: a continuity risk that is invisible either
  way round under a single number, since counting merges as commits makes them
  look like an ordinary prolific author and filtering merges out drops them off
  the table. **Comparable within a repository only** — squash-and-merge and
  rebase workflows produce no merge commits at all (18 of 88 repos with more than
  200 commits measured here are below 1%), so zero means "this project squashes",
  not "does not integrate". Both tables carry a footnote saying so.

### Changed
- **Retired the five per-ecosystem `*_assess()` functions.** `assess()` moved to
  registry dispatch, leaving `npm_assess`, `pypi_assess`, `pypi_assess2`,
  `gomod_assess` and `nuget_assess` with no callers in `src/` — only tests kept
  them alive. Removing them, plus the two helpers they orphaned
  (`get_npm_dependency_dict`, `write_csv`), takes 341 lines out of
  `kospex_dependencies.py` (1816 → 1488) and deletes a third `upsert_all`: a
  database write path nothing could reach. Unreachability was confirmed three
  ways before deleting — no non-definition references in `src/`, no registry
  `parse_ref` pointing at any of them, and no dynamic dispatch that could reach
  them. The four test files that called them directly now exercise `assess()`,
  so the behaviour they cover (#177, #178, #107, #108) is still asserted against
  the path that runs. No behaviour change. See
  `changes/202608-retire-dead-assess-functions.md`.
- **Raised the panopticas floor to `>=0.0.19`.** 0.0.19 adds a queryable tag
  vocabulary (`get_tags()`, `get_filetypes()`, `get_languages()`, derived from
  the detection rules so they cannot drift), `--json` on every panopticas
  command, and migrates its table output from prettytable to rich. **No tag was
  renamed or removed**, so stored `tech_type` values stay valid and no re-sync
  is required for correctness. `tests/test_panopticas_tag_contract.py` passes
  unchanged against 0.0.19, which is what that guard exists to confirm.

  Note the floor is not a delivery gate: since the pin was relaxed from an exact
  version, a new panopticas release already reaches fresh kospex installs
  without a kospex release. This bump states the minimum version kospex is
  tested against, and does not by itself change what users resolve.

- **The AI tags panopticas emits for `CLAUDE.md` and `GEMINI.md` have changed
  shape, and the old ones are gone.** `CLAUDE.md` was
  `|Claude|AI|Claude Code|` and is now `|AI|Claude|instructions|`; `GEMINI.md`
  was `|Gemini|AI|Gemini CLI|` and is now `|AI|Gemini|instructions|`. The
  `Claude Code` and `Gemini CLI` tags no longer exist. Nothing in kospex queries
  them, so no code change was required — but **any saved query, report or
  external consumer filtering on `Claude Code` or `Gemini CLI` will silently
  return nothing rather than erroring.**

  `tech_type` is cached at sync time, so **existing databases keep the old tags
  until their repos are re-synced.** The version-aware skip-guard in
  `Kospex.file_metadata` compares the recorded `last_panopticas_version` against
  the installed one, so the bump to 0.0.17 marks every repo for a
  `file_metadata` rebuild on its next sync — no manual reindex, but also no
  change until that sync happens.

- **Syncing a repo from a second clone is now refused instead of silently
  repointing it.** `repos._repo_id` is the primary key and every sync upserts
  `file_path` into that row, so syncing the same repo from a different directory
  used to overwrite the recorded path with no warning — losing which clone the
  existing data was built from. This is how a `KOSPEX_CODE` pointed at a
  throwaway directory could leave a repo permanently registered at a path that
  later disappeared. A sync now raises `RepoPathConflict` when the repo is
  already recorded against a **different path that still exists on disk**, and
  the check runs before any commits are ingested (they were previously written
  well before the row was repointed). A recorded path that no longer exists is
  treated as a genuine move and repoints with a WARNING, so stale rows
  self-heal. `kgit clone` checks before cloning, so nothing is downloaded for a
  repo the sync would refuse. Override with `kgit clone -force` or
  `kospex sync-directory -force`; bulk paths (`kgit clone -filename`,
  `kgit github`, `krunner git-pull`, `kospex sync-directory`) skip the
  conflicting repo and carry on. See `changes/202607-repo-path-conflict.md`.

- **`krunner todo` now needs `-save` to write to the DB.** It was the only one
  of the three observation-writing krunner commands with no opt-in — merely
  running it inserted a `GREP_TODO` row per match into `observations` (and reset
  `latest = 0` on matching prior rows). It now prints findings by default and
  writes only with `-save`, matching `branches` and `repo-size`, whose `-save`
  also defaults to off.

- **Commit-date aggregates now render in UTC.** `last_commit` and `first_commit`
  come back as `2026-07-10T07:45:56Z` rather than `2026-07-10T16:45:56+09:00` —
  the same instant, the same `days_ago`, the same status bucket, in a consistent
  zone. A column of dates in mixed offsets was never comparable by eye. The raw
  `committer_when` on each row keeps its original offset, so nothing is lost from
  the data. This is a **visible change to every "last commit" shown in the web UI
  and CLI tables**.
- **The commit log is parsed on a control-character delimiter.** The ingest
  format moved from `#`-separated to ASCII Unit Separator (`\x1f`), and the
  parser now asserts its field count instead of unpacking optimistically. See
  Fixed, below, for what the old delimiter did.
- **`KospexGit.parse_git_remote()` can now return `None`.** It previously matched
  any `scheme://host/path` and always returned a populated dict, so every
  `if not parts:` guard in the codebase was unreachable and junk URLs were given
  a plausible `repo_id`. Unrecognised URLs are now rejected. Verified against the
  live database: **0 of 109** existing repos change their `repo_id`.

- **`parse_repo_id()` and `parse_org_key()` rejected every nested organisation.**
  Both split on each `~` and required an exact part count, so an id whose org
  contains a `/` — a GitLab group and subgroup, or an ADO organisation and
  project, encoded as `~~` — returned `None`. Because `kweb2` raises **HTTP 404
  "Repository not found"** when `parse_repo_id` returns `None`, a *synced* GitLab
  subgroup repository was unreachable in the web UI and got no organisation link.
  Both now decode the org correctly. `org` is returned with a real `/`, matching
  the `_git_owner` column; `org_key` stays encoded, because it is a URL path
  segment (`/org/{org_key}`) and a `/` would split the route in two. Each
  rejects the other's shape: a `~` left after decoding `~~` separates an org from
  a repo, so `parse_org_key` refuses every `repo_id` and `parse_repo_id` refuses
  a nested `org_key`. That keeps the `{id}` pages — `/tenure/`, `/landscape/`,
  `/dependencies/`, `/osi/` and others — scoped to the repository rather than to
  an organisation that does not exist.

- **`org_key` disagreed between the SQL and the parser.** Three queries built it
  as `_git_server || '~' || _git_owner`, yielding `gitlab.com~group/subgroup`,
  while the parser produced `gitlab.com~group~~subgroup`. Anything joining across
  the two returned nothing — silently, since an empty join is a valid result. The
  queries now encode to match. GitHub ids are unaffected: for a flat org the two
  forms are the same string, which is why this never surfaced.

- **Azure DevOps repo names ending in `.`, `g`, `i` or `t` were truncated.**
  `rstrip(".git")` takes a *character set*, not a suffix, so a repository named
  `digit` became `d`. It ran before both the `dev.azure.com` and
  `*.visualstudio.com` branches, so both were affected. Now `removesuffix`.

- **A trailing slash made a valid clone URL unparseable.** The parsers allowed a
  trailing slash inconsistently — one in the generic rule, any number in the ADO
  and Bitbucket Server rules, none at all in the scp-style rule — so
  `https://github.com/acme/svc/` and `git@github.com:acme/svc.git/` returned
  `None`. Callers compensated with their own `rstrip("/")`, but the sync path did
  not, so a repository cloned with a trailing slash cloned successfully and then
  failed to parse on sync. Trailing slashes are now normalised once, before any
  rule sees the URL.

### Removed
- **`KospexGit.sync_repo`** — an abandoned Oct 2025 "work in progress refactor"
  of `Kospex.sync_repo` with no callers anywhere. It could not have run (it
  called four methods that do not exist on `KospexGit`) and had drifted behind
  the live method in two ways that would have corrupted data if it ever were
  wired up: no `author_email`/`committer_email` lowercasing, and no
  `developer_stats` update.

- **`kospex_mergestat`** — 154 lines of dead code that shipped in every wheel.
  Mergestat was the prototype's git-query engine, replaced by direct git wrapping
  in `d12d3dc` (2023-12-03); nothing has imported it since, and the module's own
  header said so. Verified orphaned before deletion — no live imports, tests,
  docs or packaging references beyond its `py-modules` entry. See
  `changes/202608-remove-kospex-mergestat.md`.

### Fixed
- **Every Go dependency lookup failed, so Go rows carried no advisory data.**
  `clean_version_spec()` strips a leading `v`, which is right for npm and pypi
  where it is decoration and wrong for Go where it is part of the canonical
  module version — deps.dev returns 200 for `v0.9.1` and 404 for `0.9.1`. Both
  scan paths normalised every ecosystem through it, so Go rows were written with
  no `advisories`, no `versions_behind` and a misleading `resolution` of
  `package_not_found`. Wrong data rather than missing data, with nothing to
  indicate a failure. The helper now takes the `package_type` and preserves the
  prefix for ecosystems where it is canonical. This arrived through the
  deduplication work itself: `gomod_assess()` passed the raw version and was
  correct, and consolidating the five enrichment paths onto one shared path
  propagated the npm/pypi behaviour to Go. Any Go row written since the `krunner
  osi` go.mod support needs a re-sync to be corrected. See
  `changes/202608-go-version-v-prefix.md`.
- **`kospex sca -dev` did nothing, and `sca` and `deps` disagreed on the same
  file.** `sca` builds its kwargs with `params = locals()`, producing `dev`,
  while `assess()` read `dev_deps` — so the flag never arrived and dev
  dependencies were silently dropped, despite defaulting to on and being
  documented as "Include dev/test dependencies". `deps` set `dev_deps`
  correctly, so the two commands returned different results for identical input.
  Extraction is now unconditional and complete: dev dependencies are always
  recorded and tagged `package_use = 'dev'`, with the flag controlling only what
  the printed table shows. A partial result was also what blocked a whole-file
  demote in `assess()` (#151). Closes #181.
- **`assess()` reached six hand-rolled branches to pick a parser, where `krunner
  osi` used the registry.** `kospex sca` / `kospex deps` now dispatch through
  `classify()` and `resolve_parser()` like `osi` does, with one shared enrichment
  path replacing five per-ecosystem ones. That removes three divergences: npm
  rows stored a stripped `package_version` where `osi` stored the declared text
  (so the same dependency scanned both ways produced two rows), `requirements.txt`
  and `pyproject.toml` rows never set `package_use`, and NuGet reached deps.dev
  as `"NuGet"` against the registry's `"nuget"`. Advances #180. See
  `changes/202608-assess-registry-dispatch-c2a.md`.
- **The table-introspection cache served one in-memory database's tables to
  another.** `_db_key()` keyed in-memory databases by `id(db)` as a
  "per-instance key", but `id()` is unique only among *live* objects and CPython
  reuses addresses aggressively — 300 in-memory databases produced just 8
  distinct keys, and 292 of 300 lookups returned a dead database's table set.
  `KospexData` validates every table name against this cache before
  interpolating it into SQL, so a stale answer rejects tables that exist,
  raising `ValueError: Table '<name>' is not a known Kospex table`. File-backed
  databases key on their path and were never affected, so the CLI and web UI
  were correct; the defect was latent for anything building a database in
  memory, which `KospexQuery.create_memory_kospex_query()` — used by `krunner
  osi` — does. In-memory databases are no longer cached at all: the read costs
  ~1.1us against ~10us for a file-backed one, so there was nothing to protect,
  and a database built up table by table at runtime should not be cached anyway.
  Closes #184. See `changes/202608-introspect-in-memory-cache-key.md`.
- **`krunner osi` skipped Go and .NET dependency files entirely.** `osi` matched
  manifests with a substring chain while `kospex sca` used its own predicates, so
  `go.mod` and `*.csproj` were handled by one path and silently dropped by the
  other. Both now dispatch off the extractor registry — `classify()` selects the
  entry, `resolve_parser()` turns its `parse_ref` into a callable, and
  `package_type` comes from the entry rather than an `ecosystem` mapping that
  could drift. On the reference estate this is **175 dependency rows that `osi`
  previously produced none of** (168 Go, 7 NuGet). The registry's coverage-matrix
  test now asserts parity instead of recording the gap, and a second test fails
  any entry claiming only one scanner, so it cannot reopen quietly. Requirements
  matching also delegates to `panopticas.is_pip_requirements`, which is correct
  in both directions where kospex was not: it matches
  `requirements-wheel-*.txt` (excluded before by a second hyphen) and rejects
  `requirements.py` / `.rst` / `.lock`, which the substring check parsed as
  manifests. Closes #107, advances #180. See
  `changes/202608-osi-registry-dispatch-c1.md`.
- **NuGet dependencies were never persisted by any path.** `nuget_assess()` built
  its records, printed them as a table and fell off the end without returning
  them, and `assess()`'s dispatch discarded the result anyway — two independent
  bugs, so fixing either alone changed nothing. `.csproj` parsing now lives in
  `kospex/extractors/nuget.py`, shared by both scan paths, and is hardened against
  CWE-776 (uncontrolled XML entity expansion): manifests come from cloned
  third-party repositories, and Python's ElementTree expands internal entities —
  four nested levels reach 10,000 characters. A `DOCTYPE` is refused before
  parsing, which no legitimate MSBuild project file carries. Closes #107.
- **go.mod reported fewer dependencies than it declares, in three ways.** Single-line
  `require <module> <version>` directives were never parsed — `parse_go_mod_from_file()`
  gated every parse path behind an exact `require (` line, so the one-per-line form
  that `go mod init` plus a `go get` produces was skipped entirely, and a repo using it
  reported zero Go dependencies. `// indirect` modules were parsed and then discarded
  by `gomod_assess()`, so transitive Go dependencies never reached `dependency_data` at
  all; they are now recorded as `PACKAGE_USE_TRANSITIVE`, with the same deps.dev
  enrichment as direct modules. And a bare comment line inside a `require ( ... )` block
  was recorded as a module named `//`, because it satisfied the two-parts test. Direct
  modules now also carry `PACKAGE_USE_DIRECT`, which `gomod_assess()` never set.
  `exclude` / `replace` / `retract` directives remain excluded — previously only
  incidentally, now deliberately and with a test. **go.mod repos will report more
  dependencies after the next sync**: transitive rows appear where there were none, and
  repos using single-line requires gain dependencies they never had. Nothing is deleted.
  Closes #177 and #178. See `changes/202608-gomod-transitive-and-single-require.md`.
- **Merge commits were counted as authorship, inflating whoever merged.**
  `commit_stats()` counted every row with `COUNT(*)`, so a merge added one to the
  person who merged — typically a maintainer, lead or release manager, which is
  exactly the population `key_person()` exists to measure. A commit now counts as
  authorship unless it is a *clean* merge (`parents <= 1 OR _files > 0`); a merge
  carrying content of its own, such as a conflict resolution, exists in no parent
  and is real work by the merger, so it still counts. `parents` is NULL for
  commits synced before this release, so the `_files` clause carries those rows —
  the rule is evaluated per row and needs no migration flag on a partially
  re-synced estate, and no follow-up once `parents` is populated. Closes #170.
  See `changes/202608-merge-commits-and-authorship.md`.
- **A `#` in an author or committer email silently corrupted every later field.**
  The commit ingest split git's output on `#`, which is legal in both a name and
  an email. One `#` shifted every subsequent field and the last field absorbed
  the remainder, with no error. `NixOS/nixpkgs` has 97 commits authored
  `git#v1@kaction.cc`, which parsed as `author_email='git'` and
  `committer_name='v1@kaction.cc'` — and `author_email` is the primary developer
  identity key, so those commits attributed to a developer called `git`. The
  database could not reveal this: querying for `#` in any field returns zero rows
  because the parse consumed the delimiter before the insert. Closes #163.
- **`file_metadata.committer_when` was NULL for non-ASCII filenames.** git quotes
  such paths as `"caf\303\251.py"` unless `core.quotePath=false` is set, and the
  quoted form never matched the path panopticas walked. All git walks now disable
  quoting. Closes #116.
- **Repository and developer "last commit" dates could be wrong by up to 17
  hours.** Commit dates are stored as ISO-8601 text carrying each committer's
  local UTC offset, and text comparison of ISO-8601 is only valid when every
  value shares one offset — there are 33 distinct offsets across 254,997 commits.
  `MAX(committer_when)` therefore returned the wrong row whenever the true latest
  commit had a more westerly offset than a near tie. Measured against the live
  database: **7 of 109** repo `last_commit` values, **54 of 19,448** developer
  last-commits, and **411 of 218,101** per-file latests. Aggregates and ordering
  now run on the true instant. `KospexData` gains `select_latest_date()`,
  `select_earliest_date()` and `order_by_date()` so the policy lives in one
  place. No backfill needed — this changes how stored data is read, not what is
  stored. Closes #154. See `changes/202608-utc-date-ordering.md`.
- **A `file-metadata` rebuild spawned one `git log` per file.** `get_repo_files()`
  ran a subprocess for every file in the repo, so the cost scaled with the file
  count rather than with git's work — a run over ~105 repos was still on repo 21
  after 40 minutes and was abandoned, leaving the estate partially re-tagged. It
  now does a single walk per repo: **19x** faster on `pallets/click`, **57x** on
  `facebook/react`, **167x** on `babel/babel`. Closes #152. See
  `changes/202608-repo-files-single-git-walk.md`.
- **Remote URLs with embedded credentials wrote the password into `repo_id`.**
  `https://user:pw@host/o/r.git` produced `user:pw@host~~o/r` — and `repo_id` is a
  primary key across `commits`, `commit_files` and `file_metadata`, and is
  rendered in the web UI. Hosts are now normalised through `urlparse().hostname`,
  which drops credentials and the port. That also makes the SSH and HTTPS clone
  URLs for one Bitbucket Server or Azure DevOps repository resolve to the same
  `repo_id`, where they previously produced two.
- **A clean install never applied its database migrations.**
  `connect_or_create_kospex_db()` built the frozen v2 baseline schema and created
  an empty `schema_migrations` table, but nothing ran the migrations — only
  `kospex upgrade-db -apply` did, and no first-run command calls it. A brand-new
  database was therefore three migrations behind on first use, which broke two
  paths outright: `kgit clone` / `kgit pull` raised `no such column: last_fetch`,
  and a dependency save raised `table dependency_data has no column named
  resolution`. `kospex init` did not touch the database at all, so nothing in the
  normal setup path closed the gap. A fresh install now comes out at version 5
  with all three applied. The `new_db` test also treats a database file with no
  `kospex_config` table as new, which repairs one left behind by the kweb bug
  below — `os.path.isfile()` alone would have left it unmigrated permanently.
- **kweb crashed on a clean install, and poisoned the database for later runs.**
  `kweb2.py` had no startup hook and reached the database only through
  `KospexQuery`, which opens the path directly with sqlite_utils — creating an
  empty file when none exists. Running kweb first on a clean install therefore
  produced `sqlite3.OperationalError: no such table: kospex_config` on every
  request, and left a zero-table file behind that made `os.path.isfile()` true so
  the schema was never bootstrapped afterwards either. A FastAPI `lifespan` hook
  now builds and migrates the schema once per server boot, before any request.
  Startup failure is logged rather than fatal.
- **`kospex init` reported a broken setup as healthy.** It validated
  directories, permissions, environment variables and logging, but never the
  database — so on a clean install it printed `Overall Status: HEALTHY` over a
  database three migrations behind that would crash `kgit pull`. A behind or
  unwritable database is now a critical issue. `kospex init --validate` gained a
  `Database:` block reporting what the bootstrap actually did ("created during
  this invocation, 3 migration(s) applied"), which is honest about the fact that
  the module-level `Kospex()` creates the database at import — so "does it
  exist?" is always true by the time the command body runs. `kospex
  system-status` printed a `Database table version status` heading followed by
  nothing; it now shows version, applied count and any pending migrations.

- **A failed dependency save left a manifest with zero current dependencies.**
  `save_dependencies()` ran its demote (`UPDATE ... SET latest = 0` for every
  prior row of the `(_repo_id, file_path)` being rewritten) and its
  `upsert_all()` as two statements with no transaction. If the upsert failed,
  the demote was already committed and the replacement rows were never written,
  so every "current dependencies" view for that file read empty — silently,
  because the demote itself succeeded. The rows survived at `latest=0` (the
  demote is an UPDATE, never a DELETE), so the data was recoverable, but it was
  no longer reported. The two statements now run inside a single
  `Database.atomic()` transaction, so a failed upsert rolls the demote back and
  the previous dependency set stays current. `sqlite-utils>=4.1.1` is now
  declared in `pyproject.toml`, matching the existing `requirements.txt` pin:
  `atomic()` issues an explicit `BEGIN`, and sqlite3's `with conn:` does **not**
  roll the demote back here. See `changes/202608-save-dependencies-atomic.md`.
- **`kospex list-repos -db -repo_id` returned no rows.** `list-repos` defines
  `-repo_id` as an `is_flag` option meaning "add the Repo ID column to the
  output", but the whole kwargs dict is forwarded to
  `KospexData.set_params_by_id()`, which read `repo_id=True` as a scope value
  and emitted `WHERE _repo_id = 1` — matching nothing. The same dict also
  carries display-only keys such as `db=True`, which defeated the
  `any(id_params.values())` all-scope test and sent an unscoped call down an
  error branch that printed `ERROR: can't identify {...}` to stdout while
  correctly applying no filter. Scope resolution now considers only `repo_id`,
  `org_key` and `server`, and only when they hold a non-empty string; anything
  else means "all scope". Also removed a leftover `print(kwargs)` debug
  statement from `Kospex.list_repos()`, so `-db` output is no longer preceded
  by a raw params dict. Row counts for `-db`, `-db -repo_id` and
  `-db -server SERVER` now match the `repos` table exactly.

- **Renamed and removed dependencies stayed flagged as current forever.**
  `save_dependencies` demoted prior rows keyed on `(_repo_id, file_path,
  package_name)`, taking the name from the *incoming* record — so the demote
  only ran for names present in the batch. Two classes of row were left stuck
  at `latest = 1`. **Renamed packages:** `package_name` is part of the
  `dependency_data` primary key, so a parser change that derives a different
  name inserts a new row rather than updating the old one, and a demote keyed
  on the new name never reaches the predecessor — after the PEP 508 parser
  above began separating extras, `mkdocstrings[python]` (`package_not_found`)
  and `mkdocstrings` (`resolved`) were both current for the same file, so a
  repo reported 17 dependencies where 16 was correct. **Removed dependencies:**
  a package deleted from a manifest has no incoming record at all, so nothing
  ever demoted it — delete a package from `requirements.txt`, re-parse, and
  kospex kept reporting it as a current dependency. This second one predates
  the parser work. The demote is now keyed on `(_repo_id, file_path)`: a
  re-parse supersedes everything previously extracted from that manifest,
  whatever those packages were called.

  This does not grow the table — the demote is an `UPDATE`, never a `DELETE`,
  and row count is driven by the upsert primary key (chiefly `hash`). Only the
  `latest` flag changes. Existing stale rows need no migration; they are
  demoted by the next re-parse of their file. One behaviour change worth
  knowing: a *partial* parse now demotes packages it failed to re-extract,
  where previously they were left looking current. `krunner osi` accumulates
  every file and writes once, so it is not exposed to that.
- **Unpinned Python dependencies were silently dropped and never reached
  `dependency_data`.** `parse_pypi_package_declaration` substring-tested version
  operators against the whole declaration — *including the environment marker* —
  then split on the first one found. Four consequences: markers leaked into the
  package name (`requests; sys_platform == 'win32'` parsed as a package called
  `requests; sys_platform`); `>=` was tested before `~=`, so a `~=` spec split on
  the marker's operator; neither field was stripped, leaving `"hypothesis "` and
  `" 3.30"`; and unpinned declarations plus `<`, `<=`, `!=` and `===` specs
  returned `None`, which `parse_pip_requirements_file` discards. Measured on a
  synced copy of `theskumar/python-dotenv`, whose `requirements.txt` declares ten
  packages with nine unpinned: `dependency_data` held **one row**. Parsing now
  uses `packaging.requirements.Requirement` (PEP 508, already a dependency of
  this module); an unversioned declaration is a valid requirement and records an
  empty `package_version`, matching how the `pyproject.toml` path already handles
  it. `None` is now reserved for lines that are not requirements at all — URLs,
  `-e .`, `-r other.txt`. Declared names and multi-specifier text are preserved
  verbatim rather than canonicalised, because `package_name` and
  `package_version` are both part of the `dependency_data` primary key and
  rewriting either would insert duplicate rows on re-sync. Closes
  [#29](https://github.com/kospex/kospex/issues/29).

  **A re-parse is required, and the numbers will get worse.** The mangling
  happened at parse time, so existing databases cannot be repaired in place.
  Re-run whichever command populated `dependency_data` — `krunner osi -all` for
  the whole install, `krunner osi <repo_id>` for one repo, or `kospex deps` /
  `kospex sca` for a single file or repo. **`kospex sync` does not re-parse
  dependencies**; it populates commits and `file_metadata`, and nothing in
  `kospex_core.py` writes `dependency_data`. After the re-parse, dependency
  counts rise and freshness figures fall, because previously-dropped unpinned
  packages reappear as rows with no resolvable version. That is the parser
  reporting what was always there, not a regression.
- **Unresolved dependencies rendered as green / "Up to Date" on
  `supply_chain.html`.** PR #106 normalised `versions_behind` to `null` for
  unresolved dependencies, and in JavaScript `null <= 2` is *true* — so a package
  whose version could not be determined at all drew in the most reassuring state
  available. The same coercion affected size: `d3.scaleLinear()` treats `null` as
  0 and returns the range minimum, so those nodes also drew smallest, reading as
  "least versions behind". Adds an `isUnresolved()` guard applied at every site
  that consumed `versions_behind` — fill colour, status class, status text, size,
  hover tooltip and detail panel, the last two of which printed a literal
  `null` — plus a grey legend entry, "Unresolved — version could not be
  determined". A package that is both unresolved *and* vulnerable still shows as
  vulnerable, matching the precedence used elsewhere. Closes
  [#109](https://github.com/kospex/kospex/issues/109). This is the view-layer
  half of the same problem as #29 above: fixing the parser alone increases the
  number of `null` rows, which would have moved the misreporting from the data
  layer to the view layer.
- **`krunner todo` no longer records TODOs from git's own hook samples.** The
  grep had no path operand, so it recursed into `.git/` and logged four bogus
  `GREP_TODO` observations per repo from the `.git/hooks/*.sample` files git
  ships. It now passes an explicit pattern and path with `--exclude-dir=.git`,
  and runs in the repo via `cwd=` instead of relying on `set_repo_dir()` having
  chdir'd the process (with a hand-rolled `os.chdir` to undo it). krunner now
  contains no `os.chdir` and no `os.system` at all. See
  `changes/202607-krunner-todo-cwd.md`.
- **`krunner branches` no longer aborts the whole run on one missing clone.**
  `repos.file_path` records where a repo's clone lives on disk, and that path can
  stop existing at any time — the clone is deleted, moved, or was only ever a
  throwaway directory. `KospexGit.get_branches()` chdir'd into it with no guard,
  so a single stale row raised `FileNotFoundError` and killed the scan for every
  remaining repo (104 healthy repos skipped because of one). `get_branches()` now
  runs git with `cwd=` instead of `os.chdir()`, so neither a missing directory nor
  a failing git command can strand the process working directory, and `branches`
  skips unreadable repos and carries on. A path that exists but isn't a git repo
  is handled the same way. See `changes/202607-krunner-error-tracking.md`.

### Security

- **Bumped `click` 8.3.1 → 8.3.3** for CVE-2026-7246 (GHSA-47fr-3ffg-hgmw): command
  injection through the `filename` argument of `click.edit()`, which launches the editor
  through a shell (CWE-78). kospex does not call `click.edit()`, and neither does any of its
  installed dependencies, so kospex itself was not exploitable. The bump still matters: kospex
  pins `click` exactly, so every install got the vulnerable version and could not upgrade it
  on its own.

## 0.0.40 - 2026-07-27

### Added
- **Dependency resolution status — categorise & record why a deps.dev lookup
  failed**. When kospex enriches a dependency via deps.dev, the lookup can come
  back empty; previously that was flattened to `versions_behind = "Unknown"`
  (from `krunner osi`) or `""` (from `sca`) — one opaque bucket that lost the
  *reason*. A new nullable `dependency_data.resolution` column (migration `0005`)
  now classifies every lookup into one of six categories: `resolved`,
  `no_version`, `unresolved_spec` (a range/git-URL/`workspace:*`/`latest`, etc.),
  `version_yanked` (package exists on deps.dev but that version doesn't),
  `package_not_found` (typo / private / removed), or `lookup_error` (transient
  5xx/timeout). The classifier lives at the shared `depsdev_record` enrichment
  seam, so both DB-writing paths (`krunner osi` and `assess()`/`sca`) record it,
  and every non-resolved outcome is logged at INFO for a greppable audit trail.
  The `/dependencies/` page shows the category as a badge instead of the
  misleading "Up to date". Legacy rows keep `resolution = NULL` and render as
  before until re-synced (`krunner osi -all` refreshes everything).
  **Requires `kospex upgrade-db -apply` before the upgraded code writes
  dependencies** (a DB on the old schema fails with `no such column:
  resolution`). See `changes/202607-dependency-resolution-status.md`.
  PR [#106](https://github.com/kospex/kospex/pull/106).
- **`KospexQuery.url_request_with_status()`** — a status-aware variant of
  `url_request` returning `(content, status)`, so callers can tell an HTTP 404
  apart from a transient network error. `url_request` is now a thin wrapper over
  it (single copy of the cache/fetch/upsert logic; `headers` are now actually
  passed through to the request).
- **`/osi/` shows per-file extraction status**. The Open Source Inventory now
  marks each discovered dependency file with an **"Extracted?"** column — whether
  kospex has parsed and enriched its dependencies into `dependency_data` — and a
  "Dependency extraction coverage" callout groups the files with no extracted
  details by kind: types with no parser yet (package manifests, runtime versions,
  containers), kinds recognised but not scanned for packages (SCA config,
  lockfiles), and supported files not yet scanned. Built on a new
  `kospex.extractors.registry` classifier (`classify()`) that names each
  dependency-bearing file type and its scanner support. See
  `changes/2026-07-20-osi-extraction-status-design.md` and
  `changes/2026-07-17-extractor-registry-classifier-design.md`.
  PRs [#114](https://github.com/kospex/kospex/pull/114),
  [#117](https://github.com/kospex/kospex/pull/117).

### Changed
- **`versions_behind` normalised to integer-or-NULL**. The `"Unknown"` / `""`
  string sentinels are no longer written for unresolved dependencies — a
  resolved dependency stores an integer (0 = up to date) and every unresolved one
  stores `NULL`, paired with its `resolution` category (above). Downstream readers
  that assumed the sentinel should treat `NULL` as "not resolved".
- Azure DevOps and on-premise Bitbucket repos now clone to a flatter directory
  (`dev.azure.com/myorg-myproj/myrepo` instead of `dev.azure.com/myorg/myproj/_git/myrepo`),
  matching the `repo_id` that sync already generates. Existing clones under the old layout are
  orphaned on disk and can be deleted; no `repo_id` values change.
- `kgit clone` with no arguments prints help instead of exiting silently, and its help text
  documents SSH URL support.

### Fixed
- **Brace-less git renames are now parsed**. `git log --numstat` only uses the
  brace form when the old and new paths share a common leading directory or
  trailing component; with nothing in common it emits a bare `old => new` (e.g.
  `LICENSE.rst => LICENSE.txt`, or a root-level file moved into a subdirectory).
  `parse_git_rename_event` required braces, so the raw arrow string was stored
  as `commit_files.file_path` — a second, independent source of the
  `file_metadata.committer_when` NULL that surfaces as "last commit: None" on
  `/osi/`. The new path is now kept for the brace-less form. Existing rows do
  not self-heal (an incremental re-sync only reads commits newer than the last
  synced one, so the old rename commit is never re-parsed); see
  `changes/2026-07-21-rename-arrow-braceless-remediation.md` for the one-off SQL.
- **`/osi/` "last commit" no longer shows `None` for renamed files**. A
  directory-level rename (a file moved up or down a level) renders in
  `git log --numstat` with an empty brace side (e.g.
  `.github/{workflows => }/dependabot.yml`), and `parse_git_rename_event` left a
  doubled slash (`.github//dependabot.yml`). That malformed `commit_files` path
  never matched the working-tree path, so `file_metadata.committer_when` was
  left NULL and surfaced as "last commit: None". Repeated slashes are now
  collapsed after rename substitution. PR
  [#115](https://github.com/kospex/kospex/pull/115). Note: because `kospex sync`
  is incremental, rows already stored with the bad path do **not** self-heal —
  DBs synced before this fix can clear them with the one-off SQL in
  `changes/2026-07-21-commit-files-double-slash-remediation.md`. (The
  non-ASCII-filename variant of the same NULL is tracked in
  [#116](https://github.com/kospex/kospex/issues/116).)
- **`pypi_assess` no longer drops the version on multiple-specifier
  requirements**. A `requirements.txt` line with more than one version specifier
  (e.g. `requests>=1.0,<2.0`) was emitted with only `package_name` — the declared
  spec was lost and no `resolution` was recorded. It now routes through the same
  `depsdev_record` seam as every other line: the declared spec is retained as
  `package_version` and the row classifies as `unresolved_spec` (no deps.dev call,
  since the spec isn't a concrete version). Fixes
  [#108](https://github.com/kospex/kospex/issues/108).
- **`/package-check/upload` no longer 500s on unresolved dependencies**. The
  status-classification loop compared `versions_behind` with `> 6` / `> 2`; once
  unresolved rows began carrying an explicit `None` (from the `versions_behind`
  normalisation above), `None > 6` raised `TypeError` and turned the whole upload
  response into an HTTP 500 for any manifest containing a single unresolvable
  dependency (a git/URL dep, `workspace:*`, `*`, `latest`, a private/typo'd
  package, …). Fix: the classification moved into a pure `_classify_upload_status`
  helper that coalesces `versions_behind`/`advisories` to 0 before comparing and
  surfaces an honest status label (e.g. "Unresolved spec", "Not found") for the
  failure categories instead of silently reporting "Current".
- **Technology Landscape — `/tech/` drill-down link now URL-encoded**. On the
  `/landscape/` page, each technology row linked to `/tech/{Language}` using the
  raw language name, so names containing URL-special characters drilled down to
  the wrong technology (or nothing): `C#`/`F#` (the `#` started a URL fragment,
  so the server saw `/tech/C`/`/tech/F`), `C++` (the `+` decoded to a space),
  and `Visual Basic` (raw space). Fix: encode the value in
  `templates/landscape.html` with Jinja2's `urlencode` filter
  (`/tech/{{ row['Language'] | urlencode }}`); the `/tech/{tech}` FastAPI route
  auto-decodes the path param, so it receives the original language string.
  The Language name is now also a `/tech/` link (matching the repos column), so
  both columns drill into the per-technology view.
  See `changes/202606-landscape-tech-link-urlencode.md`.
- `kgit clone` now accepts scp-style SSH URLs (`git@host:org/repo.git`), completing the
  `kgit github -ssh-clone-url -out-repo-list` → `kgit clone -filename` pipeline. Previously
  every SSH URL failed with `ERROR with <url>`.
- Repo names containing dots (e.g. `dashboard.js`) no longer truncate when parsed from an SSH
  URL, which produced a wrong `repo_id` and a wrong on-disk directory.
- `clone_repo()` resolves the code directory through `HabitatConfig` instead of a bare
  `os.getenv`, so it no longer depends on a CLI entry point having populated `os.environ` at
  import. CLI behaviour is unchanged; this fixes a `TypeError` for library callers.

### Security
- Clone and pull no longer shell out via `os.system`, closing a command-injection path for
  repo URLs read from a file.
- Clone destinations are confined to the kospex code directory; a crafted Azure DevOps URL
  could previously resolve outside it.
- `/package-check/upload` now sanitises the client-supplied filename (`os.path.basename` plus a
  containment check on the resolved path), closing a path-traversal write/delete outside the
  temp directory (CWE-22).
- `krunner`'s secret-scanner commands (`trufflehog`, `gitleaks`, `semgrep`) and `krunner grep`
  now invoke their tools via argv lists instead of a shell, closing a command-injection path
  where a repository's remote-derived identifier (or the grep keyword) reached the shell
  (CWE-78). The scanners also now run against the intended repository directory rather than the
  directory kospex was launched from.

## 0.0.39 - 2026-06-14

### Fixed
- **Packaging — `templates/` and `static/` restored to the wheel**. The
  0.0.38 wheel shipped no template or static asset files (180 KB vs
  0.0.37's 526 KB; zero templates vs 50; zero static assets vs 8), so
  `kweb2`-rendered routes could not resolve any template — including
  `_entity_header.html`, surfacing as `TemplateNotFound` at
  `/repo/{repo_id}` and similar. The cause was the
  `[tool.setuptools.packages.find]` directive introduced in 0.0.38, whose
  `include = ["kospex*"]` filter restricted setuptools to packages whose
  name begins with `kospex` and excluded the sibling top-level
  `templates/` and `static/` directories from `package-data` attachment.
  Fix: extend the find directive to
  `include = ["kospex*", "templates*", "static*"]` and add
  `namespaces = true` so the data dirs are discovered as namespace
  packages without requiring `__init__.py` files. Verified by rebuilding
  the wheel and inspecting contents — 50 templates and 8 static assets
  present, including `templates/_entity_header.html`. Editable installs
  (`pip install -e .`) were unaffected (they bypass packaging), which is
  what hid the regression during local development.

## 0.0.38 - 2026-06-14

> **Note (2026-06-14)**: this release is structurally broken — the wheel
> ships no `templates/` or `static/` assets, so `kweb2`-rendered web pages
> cannot render. Use 0.0.39 or later. Root cause and fix in the 0.0.39
> §Fixed entry above.

### Added
- New `/org/{org_key}` organisation view mirroring the repo view — org Commit Summary, Developer Status, Technology Landscape, and a Repositories table linking back to each `/repo/{repo_id}`. See `changes/202605-repo-org-header-redesign.md`.
- Script-driven DB migration system at `src/kospex/db/`. Replaces the auto-`ALTER TABLE` `upgrade-db` command with numbered SQL migration files (`0003_<slug>.sql`) plus optional Python `up(db)` backfills, applied transactionally and tracked per-row in a new `schema_migrations` table. CLI: `kospex upgrade-db` (status / dry run) and `kospex upgrade-db -apply`. Framework only — no actual migration files shipped yet. See `changes/202605-db-migration-system.md`.
- `krunner osi` now parses `pnpm-lock.yaml` via the new `kospex.extractors.pnpm` module — pnpm projects produce SCA results instead of being skipped. Supports lockfile versions 5/6/9 (`direct` / `dev` / `resolved` classification). Required the `panopticas` pin bump to `0.0.16` (which added `pnpm-lock.yaml` file-type detection). PR [#101](https://github.com/kospex/kospex/pull/101).
- `kospex sca` and `kospex deps` now support `pnpm-lock.yaml` (lockfile versions 5, 6, 9)
- `package_use` field populated for pnpm packages (`direct`, `dev`, `transitive`) and npm `package.json` packages (`direct`, `dev`)
- `PACKAGE_USE_*` vocabulary constants added to `kospex_schema` for consistent cross-parser use

### Changed
- `kospex summary` now renders the per-repo table and the status-count table as Rich tables (matching `kospex orgs` / `kospex stats`) instead of PrettyTable, and prints a status legend below the summary describing the Active (≤90d) / Aging (91–180d) / Stale (181–365d) / Unmaintained (>365d) thresholds. Rendering-only change — status logic, CSV (`-out`) output, and the returned results are unchanged. See `changes/202605-summary-rich-status-legend.md`.
- Repo view (`/repo/{repo_id}`) header is now a `server / org / repo` breadcrumb with a bold title and entity label instead of the raw `repo_id`; the server and org segments are links (server → existing `/orgs/{server}`, org → the new org view). Malformed `repo_id`/`org_key` now return HTTP 404 instead of a generic 500. See `changes/202605-repo-org-header-redesign.md`.
- `KOSPEX_TABLES` / `REPO_TABLES` list constants in `kospex_schema.py` replaced by runtime introspection helpers (`get_kospex_tables(db)`, `get_repo_tables(db)`) in `src/kospex/db/introspect.py`. Eliminates "forgot to update the constant" as a class of bug — `kreaper delete-repo -repo_id` now auto-detects repo tables via PRAGMA. See `changes/202605-db-migration-system.md`.

### Removed
- Deprecated `kospex sync-dependencies` command removed — an obsolete CLI-era flow predating the repo-sync/web-UI model. Its `-file` path cloned and synced each dependency's source repo (superseded by `kospex sync` plus the `/osi/` and `/dependencies/` views); its `-repo` path was only a `NOT IMPLEMENTED!` stub. The repo-level dependency walk it gestured at is tracked for a future `kospex deps -repo`. See `changes/202605-osi-dependencies-pipeline.md`.
- Old auto-alter DB upgrade helpers (`generate_alter_table`, `apply_alter_table_commands`, `validate_square_brackets*`) — superseded by the script-driven migrator. About 250 LOC of dead code removed. See `changes/202605-db-migration-system.md`.

## 0.0.37 - 2026-05-10

### Added
- [`kgit bitbucket` Bitbucket API token support](https://github.com/kospex/kospex/issues/90) — new `BITBUCKET_API_TOKEN` env var (with optional `BITBUCKET_EMAIL` or existing `BITBUCKET_USERNAME`, mutually exclusive) ahead of Atlassian's app-password sunset. Atlassian disables all existing app passwords on **2026-06-09**; migrate before then. Accepts both unscoped Atlassian account API tokens and Bitbucket-scoped tokens (the latter need `read:project:bitbucket`, `read:repository:bitbucket`, `read:workspace:bitbucket`). See [Atlassian token management](https://support.atlassian.com/bitbucket-cloud/docs/api-tokens) and [auth recipes](https://support.atlassian.com/bitbucket-cloud/docs/using-api-tokens/). Legacy `BITBUCKET_USERNAME` + `BITBUCKET_APP_PASSWORD` still works with a stderr deprecation warning naming the cutoff; legacy code is scheduled for removal shortly after 2026-06-09. See `changes/20260507-bitbucket-api-token-support.md`.
- [`kospex commit-stats EMAIL` command](https://github.com/kospex/kospex/issues/78) — per-developer onboarding indicator reporting total commits, 90-day commits, tenure (years), and days to the Xth commit (default 11). Supports `-request_id` to scope by full `repo_id`, `org_key` (`server~owner`), or git server. Output rendered as a Rich table.
- `request_id` parameter on `KospexQuery.commits()` that dispatches to server / org_key / repo_id filters by tilde count, keeping scope filtering out of the CLI layer.
- [`-csv PATH` option on `kospex orphans`](https://github.com/kospex/kospex/issues/67) — writes orphaned repo results to a CSV file in addition to the existing on-screen PrettyTable output.
- [`krunner find-actions` command](https://github.com/kospex/kospex/issues/95) — extracts every `uses:` reference (step actions and job-level reusable workflows) from GitHub Actions workflow YAML across the repos kospex has metadata for. Outputs CSV with classification (`action_owner`, `action_name`, `pinned_version`, `pin_type` — `HASH`/`TAG`/`NONE`, and `github_action` — `yes` for `actions/*` and `github/*` owners). Useful for supply-chain audit. Introduces the new `kospex.extractors` package — first occupant of a planned family of file-type extractors.

### Changed
- `kospex orgs` output now renders as a Rich table (titled "Organizations") instead of PrettyTable, matching the style of `kospex stats`. The unused `KospexUtils.orgs_prettytable()` helper has been removed. See `changes/202605-orgs-rich-table.md`.
- Pinned `panopticas==0.0.15` (was `panopticas>=0.0.14`) — locks to a known-good release to prevent unexpected breakage from upstream changes.

### Fixed
- npm: bumped `postcss` to fix moderate XSS advisory [GHSA-qx2v-qp2m-jg93](https://github.com/advisories/GHSA-qx2v-qp2m-jg93) (was 8.5.8, transitive via tailwindcss).
- [Replaced hardcoded `VERSION` in `kospex_core.py` with `importlib.metadata`](https://github.com/kospex/kospex/issues/92) — `pyproject.toml` is now the single source of truth for the version, preventing future release version mismatches
- `kospex commit-stats` docstring was stale (copied from the deps.dev connectivity command) and now correctly describes the command.
- `krunner osi -all` no longer crashes on malformed `package.json` files (e.g. babel test fixtures) — the parser error is logged and the file skipped, letting the run complete and write `OSI-all.csv`. Also removed a spurious `ERROR: can't identify {'request_id': None}` message that appeared on startup. See `changes/20260420-krunner-osi-all-fix.md`.
- [`krunner osi` no longer crashes on malformed `pyproject.toml` files](https://github.com/kospex/kospex/issues/97) (repro: `github.com~pypa~build`, which ships `tests/packages/test-bad-syntax/pyproject.toml` as a deliberately broken fixture). `KospexDependencies.parse_pyproject_file` now catches `tomllib.TOMLDecodeError`, `OSError`, and `packaging.requirements.InvalidRequirement`, logs a warning, and returns `[]` so the run continues with the next file. See `changes/20260505-pyproject-parser-error-handling.md`.

## 0.0.36 - 2026-04-06

### Added
- [HabitatConfig centralized configuration class](https://github.com/kospex/kospex/issues/85) — new singleton in kospex namespace for all paths, config, and directory management, with 40+ unit tests
- [DuckDB git ingestion MVP](https://github.com/kospex/kospex/issues/86) — new GitDuckDB and GitIngest modules for scalable git commit and file storage
- [Commit history endpoint /history/](https://github.com/kospex/kospex/issues/84) — new web page for browsing commit history per repo
- `kospex stats REPO_ID` command — developer stats with Rich table output for key person analysis (#88)
- `developer_stats` database table for precomputed per-developer commit/file statistics with percentage columns
- `file_hotspots` database table schema
- `/summary2/` endpoint with horizontal stacked bar visualization (experimental)
- Developer with ID endpoint in kweb2
- [Assessments directory and assessment types](https://github.com/kospex/kospex/issues/87) — standardized output filenames and ~/kospex/assessments/ directory
- `kgit sync-repo` command for DuckDB sync (experimental, no UI available)
- Data schemas documentation (docs/data-schemas.md) for SQLite and DuckDB

### Changed
- [Upgraded FastAPI to 0.135.3, Starlette to 1.0.0, uvicorn to 0.43.0](https://github.com/kospex/kospex/issues/89) — migrated all 47 TemplateResponse calls to new Starlette 1.0.0 signature
- [Replaced PyGitHub with direct REST API calls](https://github.com/kospex/kospex/issues/83) — fewer dependencies, same functionality
- Renamed `kospex.py` to `kospex_cli.py` to avoid package namespace clash with the kospex package
- Bumped Python version to 3.12 in CI workflow and Docker
- Updated git import to lowercase `author_email` and `committer_email` for consistency
- Pinned `click==8.3.1`, `duckdb==1.4.3`, `prettytable==3.17.0`, `PyYAML==6.0.3` dependencies
- Auto-update developer stats after sync (`sync_repo`, `kgit clone`, `sync-directory`)
- Enhanced `KospexData.set_params_by_id()` to accept `request_id` string directly
- Added `@timer()` decorators on GitHub API methods for performance tracking
- Updated npm dependencies: chart.js 4.5.1, tailwindcss 3.4.19
- Updated `requirements.txt` from clean Docker install
- Added ChangeLog to `project.urls` in pyproject.toml

### Fixed
- Fixed UI bug on /summary/ page where headings didn't align with repo status bubbles
- Updated vulnerable version of urllib3
- Pinned `requests==2.33.0` to fix security vulnerability (GitHub Dependabot)
- [Removed accidental claude-code npm dependency and fixed npm audit vulnerabilities](https://github.com/kospex/kospex/issues/91)
- Fixed TemplateResponse breaking change with Starlette 1.0.0 — fresh installs would get 500 errors on all template-rendering endpoints

### Removed
- Flask and Werkzeug dependencies — completed FastAPI migration
- PyGitHub dependency — replaced with direct REST API
- Unused dependencies cleaned up

# 2025 Releases

## 0.0.35 - 2025-11-26

### Fixed
- [Fixed 404 by adding a favicon.ico](https://github.com/kospex/kospex/issues/76)
- [Add pyproject.toml to supported list in kospex sca]([htt](https://github.com/kospex/kospex/issues/81))
- [Implement key-person function in kospex and krunner](https://github.com/kospex/kospex/issues/82)

## 0.0.34 - 2025-10-27

### Fixed

- [Fixed a bug which crash the csv process in the krunner osi command](https://github.com/kospex/kospex/issues/76)

## 0.0.33 - 2025-10-26

### Fixed
- [Encoding type was UTF-8 can now handle UTF-16](https://github.com/kospex/kospex/issues/74)

### Work in Progress
- [Connectivity check for SSL and trusted CAs](https://github.com/kospex/kospex/issues/73)
We've done some initial work on implementing SSL CA checks.


## 0.0.32 - 2025-10-24

### Fixed
- Some issues relating to kospex dependencies with missing imports and referenced function calls

## 0.0.31 - 2025-10-24

### Added
- [In memory cache for kweb](https://github.com/kospex/kospex/issues/61)

The in-memory cache for kweb is now implemented using a simple dictionary data structure. This allows for faster lookups and reduces the need for disk I/O operations. It's only for a few endpoints (summary, developers) but can be reused for other endpoints as well.

- [Implemented MVP for krunner osi command](https://github.com/kospex/kospex/issues/72)

### Fixed
- [Repos by Tech didn't display properly](https://github.com/kospex/kospex/issues/45)

## 0.0.30 - 2025-10-06

### Added
- [Added krunner -year to developer-tech](https://github.com/kospex/kospex/issues/71)
- [Added -days to meta/author-domains](https://github.com/kospex/kospex/issues/70)

### Fixed
- [Krunner repo-size and branches don't display tables](https://github.com/kospex/kospex/issues/64)

### Work In Progress
- [Started some background code changes on email mapping](https://github.com/kospex/kospex/issues/69)

## 0.0.29 - 2025-10-03

### Added
- [Added krunner tenure command](https://github.com/kospex/kospex/issues/68)

## 0.0.28 - 2025-10-02

### Added
- [Added krunner dependencies command](https://github.com/kospex/kospex/issues/65)
- [Added krunner devs-by-tag command](https://github.com/kospex/kospex/issues/66)

## 0.0.27 - 2025-10-01

### Changed
- added a tenure field to the key_person function in KospexQuery
- bumped panopticas version to 0.0.13 for additional binary file type detection

### Added
- [krunner developer-tech function](https://github.com/kospex/kospex/issues/63)
- also created a method to load an in memory load of kospex_db and return akospex_query (create_memory_kospex_query)

## 0.0.26 - 2025-09-18

### Fixed
- [Missed a few more places to lowercase the email address](https://github.com/kospex/kospex/issues/55)

## 0.0.25 - 2025-09-17

### Added
- [Krunner file-metadata command to re-run metadata](https://github.com/kospex/kospex/issues/58)
This enables re-running metadata for files in Krunner, when there's new features in panopticas.

### Changed
- [Bumped panopticas to 0.0.12 for pipeline and CI file types](https://github.com/kospex/kospex/issues/59 )

### Fixed
- [Missed a couple of places to lowercase the email address](https://github.com/kospex/kospex/issues/55)

## 0.0.24 - 2025-09-16

### Changed
[Bumped panopticas to 0.0.11](https://github.com/kospex/kospex/issues/52)

### Added
- [Add branch observation in krunner](https://github.com/kospex/kospex/issues/53)
- [add repo size observation in krunner](https://github.com/kospex/kospex/issues/57)

### Fixed
- [Issues handling mixed cased emails in some queries](https://github.com/kospex/kospex/issues/55)
- [years active now displayed on repos page](https://github.com/kospex/kospex/issues/54)
- [Committed some files missed in email bot detection](https://github.com/kospex/kospex/issues/47)

## 0.0.23 - 2025-09-03

### Added
- [Handle Bitbucket on premise URLs for repo_id generation](https://github.com/kospex/kospex/issues/51)

### Changed
Nothing

### Fixed
Nothing

## 0.0.22 - 2025-09-02

### Added
- [Email analysis and bot detection](https://github.com/kospex/kospex/issues/47)
- [Add port and host binding for kweb, add docker awarenes](https://github.com/kospex/kospex/issues/48)
- [Minimal docker image for testing](https://github.com/kospex/kospex/issues/49)
- [Handle Azure DevOps clone urls](https://github.com/kospex/kospex/issues/50)
### Changed
Nothing

### Fixed
Nothing

## 0.0.21 - 2025-08-14

### Added
- [MVP version of logging](https://github.com/kospex/kospex/issues/22)
- [Add a collab graph link from the collab page](https://github.com/kospex/kospex/issues/42)
- [Added initial kweb testing](https://github.com/kospex/kospex/issues/46)
### Changed
- Added a leavers tenure view where we show how long they have been in an org or repo
- Removed kgit pull as we don't really need it anymore
### Fixed
- [Removed old Flask Kweb](https://github.com/kospex/kospex/issues/41)
- [Improve Sync time](https://github.com/kospex/kospex/issues/39)


## 0.0.20 - 2025-07-21

### Added
- Added a [network graph view of commit collaborators ](https://github.com/kospex/kospex/issues/38)
- Added metadata repos view to see last commit, last sync of the data
- [key person risk view in kweb based on the commit percentages](https://github.com/kospex/kospex/issues/40
### Changed
- Single developer view now displays the years active in repos and the technologies used.
- Updated [HTML views to use src/templates/_header.html](/changes/202507-template-header-updates.md)
### Fixed
- [kospex CLI exited with error code 2](/changes/click-exit-2-error.md) when no arguments are provided

## 0.0.19 - 2025-07-09

### Added
- Nothing

### Changed
- Nothing

### Fixed
- [Static files (js,css) not packaged for kweb](https://github.com/kospex/kospex/issues/37)

## 0.0.18 - 2025-07-07

## Major Changes (non breaking)

This version did a refactor from Bootstrap 4 to [TailwindCSS](https://tailwindcss.com/) and
now manages the CSS and JS files programatically and stores local versions
[Documentation for TailwindCSS web and JS assets](/web-assets.md)

Refactored from [Flask to FastAPI](https://github.com/kospex/kospex/issues/33)

### Added
- [Create local static css and js files and package management](https://github.com/kospex/kospex/issues/31)
- [Implemented Author Collaborator view](https://github.com/kospex/kospex/issues/32)
- Exposed the collaborator feature (/collab/) via the /repo/ page to show author / committer summary
- Exposed the tenure feature (/tenure/) via the /repo/ page to show stats on current commits and authors
- Better [single commit and commits per file view](https://github.com/kospex/kospex/issues/35)

### Changed
- Removed broken hotspots link from repo view

### Fixed
- Probably a few bugs here and there

## 0.0.17 - 2025-04-20

### Added
  - Implemented a pretty_table in the kospex_git class
### Changed
  - kospex --version now uses the version number in kospex_core.pyg
  - kgit --version now uses the version number in kospex_core.py
  - [Implemented PyGithub to remove some bespoke code](https://github.com/kospex/kospex/issues/28)
  - Initial work on [SSH clone issue](https://github.com/kospex/kospex/issues/7) However, still a WIP
### Fixed
  - Cleanup the requirements.txt from some experimental uses
  - Removed commented code in Git changes
  - removed some unnecessary switches in kgit github



## 0.0.16 - 2025-04-06

### Added
  - Added integration in [malicious package API in SCA](https://github.com/kospex/kospex/issues/25)
  - Added MVP [db migrations feature](https://github.com/kospex/kospex/issues/23)
### Changed
  - kospex sca now has a cut down version of kospex deps, plus a malware flag for malicious packages
  - tests/run-kdocker.sh now mounts a data directory for output, and the tests folder for scripts to run
  -
### Fixed
  - Removed some commented out dead and test code

## 0.0.15 - 2025-02-08

### Added
  - a static parse_ssh_git_url method
  - MVP sca method to eventually replace kospex deps with kospex sca
  - an Initial End Point for dependencies queries
  - kreaper can now remove all rows with repo_id from a table
  - initial [orphans feature](https://github.com/kospex/kospex/issues/20)
  - tenure functions and pages to show how long developers have worked

### Changed
  - Improved tests for Git URLs
  - Removed references to pygit2 (mostly commented out) as no longer used

### Fixed
  - Parsing of ssh urls like git@github.com:kospex/panopticas.git
  - parsing of git URLs with trailing slash which failed e.g. https://github.com/kospex/kospex/
  - kreaper can now delete a repo_id out of all tables
  - Shell escaped filenames to handle spaces in Git commands
  - Improved SCC testing so that only Git managed files are added to Metadata table



## 0.0.14 - 2025-01-15

### Added
  - a switch to orphans to allow a targe list of repos to assess
### Changed
  - KospexGit now has safer (handles "/" in org) repo_id generation when setting a repo_url

### Fixed
  - Bug fix when kospex metadata is run and not in a Git dir.


## 0.0.13 - 2025-01-06

### Added
  - Initial End Point for OSI (Open Source Inventory) queries
  - Architecture Decision Record are in /docs/adr/
  - New kospex CLI metadata function using Panopticas
  - [Use panopticas for base file detection](https://github.com/kospex/kospex/issues/11)

### Changed
  - KospexGit now uses Panopticas for the get_repo_files function

### Fixed
  - commented out the experimental graph-api which broke the workflow build, kweb kospex_query
  - Link to GitHub from the developer page when we know their GitHub handle [16](https://github.com/kospex/kospex/issues/16)

# 2024 Releases

## 0.0.12 - 2024-12-01

### Added
  - added Treemap graph which can be a toggled graph from bubble charts

### Changed
  - None

### Fixed
  - graph APIs for bubble and treemap dont dislay repos when showing developers
  - Fixed bug where landscape drilldown didn't work [Issue 15](https://github.com/kospex/kospex/issues/15)


## 0.0.11 - 2024-11-25

### Added
  - Added an <id> param to the /repos/ endpoint for easier linking
### Changed
### Fixed
 - Fixed commit slider so it works on bubble graph, removed reset button
 - Fixed bubble graph redraw overlap issue when commit slider is reduced.
 - Fixed npm parsing bug on absence of dependencies in a package.json
 - Fixed bug where repos by tech page didn't display

## 0.0.10 - 2024-11-04

### Added
  - a help section in the menu (available from /help/)
  - Intial start on header macro in jinja templates to make drilldown headings more repeatable
  - initial work on using panopticas for file type identification
  - added some static methods for generating and parsing repo_id in kospex_git
  - Implemented command on kospex CLI for feature request [kospex version command](https://github.com/kospex/kospex/issues/13)
  - Implemented [Krunner trufflehog capability to report only verified secrets](https://github.com/kospex/kospex/issues/10)

### Changed
  - Fixed how percentages and circles were created in summary view
  - added no_scc options to some commands



## VERSION - DATE

### Added
### Changed
### Fixed
