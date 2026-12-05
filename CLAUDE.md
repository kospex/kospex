# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Kospex Development Guide

## Project Overview

Kospex is a CLI tool for analyzing git repositories and code to understand developer activity, technology landscape, and code complexity. It uses SQLite database structure inspired by Mergestat lite to model git repository data.

## Architecture

### Core Components
- **kospex.py** - Main CLI entry point with Click commands
- **kospex_core.py** - Core business logic and database operations
- **kospex_git.py** - Git repository analysis and metadata extraction
- **kospex_utils.py** - Utility functions and configuration management
- **kospex_query.py** - Database query abstractions
- **kospex_schema.py** - Database schema definitions
- **kospex/db/migrator.py** - Script-driven DB migration runner
- **kospex/db/introspect.py** - Runtime table introspection helpers
- **kospex/db/migrations/** - Numbered SQL (+ optional Python) migration files
- **kospex_dependencies.py** - Dependency analysis and SCA functionality

### Web Interface Components
- **kweb2.py** - FastAPI web interface, and the target of the `kweb` entry point
- **kospex_web.py** - Core web functionality
- **kweb_help_service.py** - Help system for web interface
- **kweb_graph_service.py** - Graph visualization services
- **kweb_security.py** - Security utilities for web interface
- **kospex/web_auth.py** - kweb's login: settings, sessions and the deny-by-default middleware

### Additional Tools
- **kgit.py** - Git operations wrapper with kospex directory structure
- **krunner.py** - Batch processing and automation
- **kreaper.py** - Data deletion
- **kospex_agent.py** - Background agent for continuous repository monitoring and synchronization
- **kospex_stats.py** - Statistical analysis and reporting

### Logging System
- **kospex_logging.py** - Centralized logging infrastructure with daily rotation
- **Enhanced init system** - Comprehensive environment setup and validation
- **Per-module loggers** - Dedicated log files for each CLI tool (kospex.log, kgit.log, etc.)

## Key Dependencies

### Python Backend
- **Click** - CLI framework for command-line interface
- **FastAPI** - Web framework for the UI (`kweb2.py`), served by uvicorn
- **SQLite3/sqlite_utils** - Database operations
- **PyYAML** - Configuration file parsing
- **Jinja2** - Template engine for web interface
- **Requests** - HTTP client for API calls, including the GitHub and Bitbucket REST calls in `kospex_github.py` / `kospex_bitbucket.py`. PyGitHub was removed (LGPL v3) — call the REST API directly rather than reintroducing it.

### Frontend Assets
- **TailwindCSS** - Utility-first CSS framework
- **Chart.js** - Data visualization charts
- **D3.js** - Advanced data visualization
- **DataTables** - Interactive table functionality
- **jQuery** - DOM manipulation

### Development Tools
- **pytest** - Testing framework
- **scc** - Source code counter (external binary, optional but recommended)

## Directory Structure

```
~/kospex/          # Config files, SQLite database, and logs
  ├── config.json          # Optional logging and system configuration
  ├── kospex.db            # Main SQLite database
  ├── kospex.env           # Environment variable overrides
  ├── kospex.auth.env      # kweb passphrase and API token
  └── logs/                # Centralized logging directory
      ├── kospex.log       # Main CLI tool logs (daily rotation)
      ├── kgit.log         # Git operations logs
      ├── kweb2.log        # Web interface logs
      ├── krunner.log      # Batch processing logs
      └── kospex_agent.log # Background agent logs

~/code/            # Git repositories in GIT_SERVER/ORG/REPO format
  github.com/
    kospex/
      kospex/
  bitbucket.org/
    org/
      repo/
```

## Common Commands

### Installation & Setup
- `pip install kospex` - Install from PyPI
- `kospex init --create --verbose` - Initialize directory structure with detailed output
- `kospex init --validate` - Validate current setup without making changes
- `pip install -e .` - Development installation from source

### Core Operations
- `kospex sync-directory PATH` - Sync every git repo found under PATH to the kospex DB. Works on
  a single repo root too (`find_repos` walks from PATH itself), so this is the way to sync one
  on-disk repo.
- **There is no `kospex sync` command.** It is commented out in `kospex_cli.py` and deliberately
  parked - do not document it, and do not delete the commented block. Restoring it (an auth-free
  sync for a repo already on disk) is tracked in [#123](https://github.com/kospex/kospex/issues/123).
- `kgit clone https://github.com/owner/repo` - Clone with kospex structure (syncs by default)
- `kgit pull REPO_ID|--all|--org ORG|--server SERVER` - git pull (ff-only) + re-sync known local clones. `--org` takes `acme`, `github.com/acme`, a URL or `github.com~acme`, resolved against the orgs in the DB (any host, case-insensitive; ambiguous is an error) by `OrgSync.resolve_pull_org`
- `kgit github OWNER [-include-member] [-sync]` - list an owner's GitHub repos; a user's are only the ones they own unless `-include-member`. `-sync` runs `kgit sync --org` / `--user`
- `kgit pull --check [scope]` - offline staleness report (last_fetch / last_sync / fetch_age); no network
- `kgit pull [scope] --stale DAYS` - only repos whose last refresh (`last_fetch`, else `last_sync`) is over DAYS days old; works with `--check`. The rule is `src/kospex/staleness.py`, shared with kweb `/syncs/` (unlinked, read-only; data in `src/kospex/syncs_view.py`)
- `kgit sync --org ORG|--user USER [-inventory|-next N|-status|-history] [-active [DAYS]] [-refresh|-restart]` - list a GitHub owner's repos, save them as a run (`org_sync_runs` / `org_sync_items`), clone and sync them; resumable. `-active` syncs only repos pushed to in the last 90 (or DAYS) days, leaving the rest pending, and re-lists a run older than `KOSPEX_ORG_SYNC_REFRESH_DAYS`; `-refresh` merges a new listing into the run (missing repos become `gone`); `-restart` replaces it. Every saved listing is recorded in `org_sync_listings` (`-history`), and items carry `first_listed_at` / `archived_seen_at` across runs. Each working command is recorded in `org_sync_commands` (options, counts, token login/kind/source/expiry, never the token). Suggested commands are built by `src/kospex/org_sync_command.py` and repeat every option. Logic in `src/kospex/org_sync.py`, manifest in `src/kospex/org_sync_manifest.py`
- `kgit pull --no-prompt [scope]` - non-interactive auth (fail fast) for unattended runs
- **`kgit sync-repo` and `kospex init-duckdb` are commented out**, along with the `duckdb`
  dependency in `pyproject.toml`. They were a DuckDB proof of concept, parked while its
  feasibility and usefulness are researched. `src/kospex/git_duckdb.py` and `git_ingest.py`
  remain but nothing in kospex calls them. Don't delete the commented blocks.
- `kospex developers -repo PATH/TO/REPO` - Show active developers
- `kospex tech-landscape -metadata` - Show technology stack overview
- `kospex summary` - Overview of all synced repositories
- `kospex stats REPO_ID` - Show developer stats for a repo (key person analysis, Rich table)
- `kospex sca -package TYPE:NAME[@VERSION]` - Look up one package on deps.dev instead of a file; a Releases table of first and latest release with age, plus "(any)" rows only when a pre-release gives a different answer, and counts (versions, pre-releases, deprecated, releases in 12 months). Always fetches fresh, bypassing url_cache. Latest uses `_latest_release()`, the same rule as versions_behind (TYPE from `registry.package_types()`). `@VERSION` (split on the last `@`, so npm scopes work) adds a Requested row, releases behind, and an advisories table with GHSA/PYSEC aliases merged (`KospexDependencies.version_detail()` / `advisories()`). deps.dev's `cvss3Score: 0` with no vector means unscored, shown as `-`. `-osv` (needs `@VERSION`) appends OSV's advisories after deps.dev's: fixed version, worst severity (CVSS v3 scored by `src/kospex/scoring/cvss.py`, v4 not scored), withdrawn marked, and a comparison with deps.dev; an OSV failure changes nothing above it. Code is in `src/kospex/integrations/osv/`. Design: `changes/202611-osv-integration.md`
- `kospex advisory-history -package TYPE:NAME[@VERSION] [-limit N] [-pre] [-json]` - Advisories per release of one package from OSV (`OsvClient.querybatch`, one POST per 1000 versions; deps.dev supplies the release list). Window goes back from `@VERSION` or the latest by version number, not publish date. Prints a stable-release % summary overall and per major, and `next_clean`, the first stable non-deprecated release after the start with zero non-withdrawn advisories. Wording is "no known advisories", never "safe": it only means OSV lists none. A lookup that failed is `?` / `null`, never 0. Logic is pure functions in `src/kospex/integrations/osv/queries.py`. `extract_purl` (#244) is not used by it. Design: `changes/202611-advisory-history.md`
- `kospex sca -dependabot FILE -out OUT -next-clean` - Adds `sca_next_clean_*` fields (first stable non-deprecated release above `current_version` with no non-withdrawn OSV advisory), per package via `OsvClient.querybatch` + the pure functions in `integrations/osv/queries.py`. Off by default (no flag = unchanged output, nothing sent to OSV). Never changes `sca_status`; stops asking OSV after 3 failed batches in a row. Duplicates ~25 lines of `_advisory_history_data` orchestration until the refactor. Design: `changes/202611-sca-next-clean.md`
- `kospex snyk probe|orgs|projects|issues|vulns` - Read-only Snyk REST queries (SCA). `SNYK_TOKEN` comes from the env or `kospex.env`. Nothing is saved to the DB. `issues -package jackson-databind` lists affected projects; `vulns` gives vulnerability → projects affected. Most of the Snyk API is Enterprise-only: the free plan returns 403 for projects and issues, so run `probe` first. Code is in `src/kospex/integrations/snyk/` (client / queries / cli). Vendor integrations go under `kospex/integrations/<vendor>/`, not in flat `src/` modules. Design: `changes/202611-snyk-api-experiment.md`
- `krunner key-person REPO_ID|-all|-org ORG_KEY|-server SERVER [-top N|-all-authors] [-days 90]` - Key people per repo across a scope. Shows the top N all time plus the top N active, so up to 2N people per repo.
- `krunner bus-factor SCOPE [-threshold 50[,80[,90]]] [-days 90]` - Fewest authors reaching each threshold % of commits, for all time and the active window. Merges are excluded. The table shows the bots-excluded figure; the CSV has both.
  - **Output:** both commands show a table by default. `-out FILE [-overwrite]` also writes the CSV, and `-stdout` writes only the CSV.
  - **Spreadsheet-safe CSV:** values are escaped by default (CWE-1236, `krunner_utils.spreadsheet_safe`). `-raw` writes them as stored.
  - **Code:** the logic is pure functions in `src/kospex/authorship.py` over `KospexQuery.author_commit_aggregates()`.

### Logging Control (Global Options)
- `kospex --debug COMMAND` - Enable debug-level logging for detailed troubleshooting
- `kospex --verbose COMMAND` - Enable verbose output and INFO-level logging
- `kospex --quiet COMMAND` - Reduce output to errors only
- `kospex --log-console COMMAND` - Show log messages on console as well as in files

### Background Agent Operations
- `kospex-agent start` - Start continuous repository monitoring (default 5-minute interval)
- `kospex-agent start --interval 60` - Start with custom interval (60 seconds)
- `kospex-agent --debug start` - Start agent with debug logging enabled
- `kospex-agent status` - Check repository and agent status
- `kospex-agent test` - Test repository update checking functionality

### Web Interface
- `kweb` - Start the web interface (entry point for `kweb2:main`)
- `python run_fastapi.py` - Start FastAPI web interface (development)
- `python kweb2.py` - Start FastAPI web interface (default: localhost:8000)
- `python kweb2.py --host 0.0.0.0 --port 8080` - Start with custom host/port
- `python kweb2.py --debug` - Start with debug mode and auto-reload
- `python kweb2.py --help` - Show web server options

### Development & Testing
- `pytest` - Run all tests (no additional setup required)
- `pytest tests/test_kospex.py` - Run specific test file  
- `pytest -v` - Run tests with verbose output
- `pytest -k "test_name"` - Run specific test by name pattern
- `python -m kospex COMMAND --help` - Get help for specific commands
- `npm run build` - Build frontend assets (runs build-static.js + CSS)
- `npm run build-css` - Build Tailwind CSS only
- `npm run dev` - Watch mode for CSS development (equivalent to build-css-watch)

### Database Operations
- `kospex upgrade-db` - Show DB migration status (dry run by default)
- `kospex upgrade-db -apply` - Apply pending DB migrations from `src/kospex/db/migrations/`
- `kospex system-status` - Check system health (includes "Summary stats coverage")
- `kospex rebuild developer-stats REPO_ID|-all|-org ORG_KEY|-server SERVER [-dry-run]` - Recompute derived data from the DB without re-syncing. `kospex rebuild list` shows the tasks. Tasks live in the `TASKS` registry in `src/kospex_rebuild.py`; adding one entry adds the subcommand.
- `kospex list-repos` - List all synced repositories
- `kospex db status` - Size, journal mode, schema version, free disk and backups
- `kospex db backup [-out PATH] [-label TEXT] [-list] [-prune -keep N [-apply]]` - Verified single-file backup via SQLite's backup API, in `backups/` beside the DB. Never copy `kospex.db` with `cp`: in WAL mode that loses rows
- `kospex db journal-mode [wal|delete] [-apply]` - New DBs are WAL; existing ones change only here. A transaction that reads before writing must use `kospex.db.transaction.write_transaction`, not `db.atomic()`, or WAL fails it with `database is locked`

## Development Workflow

### Setting Up Development Environment
1. Clone repository: `git clone https://github.com/kospex/kospex`
2. Install in dev mode: `pip install -e .`
3. Install scc binary for complexity analysis
4. Run `kospex init --create` to set up directories
5. Install frontend dependencies: `npm install`

### Change Documentation
- Each feature or significant change should have a markdown file in `/changes/`
- Naming convention: `YYYYMM-short-description.md` (e.g. `202604-developer-stats-table.md`)
- Include: overview, files changed, usage, and implementation notes
- These docs serve as context for future development and release planning

### Dependency parsers — read `docs/dependency-details.md` first

Before changing, adding or debugging an extractor, read
[`docs/dependency-details.md`](docs/dependency-details.md). It has one section per
dependency file type in the registry — those with parsers, those it classifies but
cannot read, those that declare no packages, and those with no entry — and
each one records **what raises, what legitimately returns `[]`, the quirks and
decisions, upstream documentation links, and a "drift watch"** naming what to check
when that format changes.

It exists because this behaviour is otherwise only recoverable by reading the parser
and its tests, and because most of it is a *decision* rather than an implementation
detail: the `module` and `<Project>` gates were each measured against every real file
of that format first, the DOCTYPE refusal must stay outside the read's `try`, and the
one remaining silent skip in the pnpm parser is deliberate and explained there.

- **Add to it in the same PR as a parser change.** Notes that live only in a commit
  message are not found by the next person to touch the file.
- **The error contract is the load-bearing part**: an unreadable manifest must raise
  `UnreadableManifest`, never return `[]`, because `classify_outcome` reaches
  `PARSE_ERROR` solely from its `error is not None` branch — so `[]` is recorded as
  `empty`, meaning "read, and genuinely declares nothing". That page states the three
  categories.
- Two sibling pages: [`docs/dependency-flags.md`](docs/dependency-flags.md) for what
  each format *states* (dev / optional / install-script / attribution, quoted from
  upstream), and [`docs/data-schemas.md`](docs/data-schemas.md) for the columns those
  values land in. Check all three before concluding a fact is unrecorded.

**It is intentionally not linked from any other page and not in `sitemap.xml`.** Do
not add it to either — it is tracked as internal notes for now and may be published
deliberately later. Linking it from here is fine; this file is not part of the site.

### Adding a Database Migration

The kospex DB schema is evolved via numbered migration files under `src/kospex/db/migrations/`. The runner is `src/kospex/db/migrator.py`. See `src/kospex/db/migrations/README.md` for the full conventions and limitations; quick reference:

1. **Pick the next prefix.** `0003`–`0014` exist, so the next new migration is `0015`. Check `src/kospex/db/migrations/` rather than trusting this number — new migrations always go at the end (next sequential number) and are never renumbered. The `KOSPEX_DB_VERSION = 2` constant in `kospex_schema.py` is the frozen *baseline*, not the current version; the live version is `max(baseline, max(sequence))`, so a fully migrated DB currently reports 14.
2. **Create `NNNN_<short-slug>.sql`** with the schema change. Plain SQL, `--` comments allowed. Do NOT include `BEGIN` / `COMMIT` / `ROLLBACK` — the runner manages the transaction.
3. **Add the column in the migration ONLY — never also in `kospex_schema.py`.** The `SQL_CREATE_*` constants are the frozen baseline. A newly created DB runs the baseline `CREATE TABLE` and *then* bootstraps the migrations, so a column declared in both places fails with `duplicate column name` on **every clean install** — while an existing DB, which only runs the migration, works fine and hides it. Confirm by checking a column an earlier migration added: `resolution` (from `0005`) and the `0006` columns are all absent from `SQL_CREATE_DEPENDENCY_DATA`. `tests/test_version_constraint_columns.py::TestSchema::test_baseline_create_table_does_not_declare_them` guards this.
4. **(Optional) Create `NNNN_<short-slug>.py`** with the same prefix and slug for data backfills. Must export `def up(db): ...` — runs after the SQL in the same transaction. Raise to roll back the whole migration.
5. **Do not edit a migration once committed and shipped.** Write a new forward migration instead. Checksums in `schema_migrations` will warn on tampering.
6. **Verify locally:** `kospex upgrade-db` (status / dry run), then `kospex upgrade-db -apply` (execute against `~/kospex/kospex.db`). Back up the DB first. A *newly created* DB needs neither — see below.
7. **Watch for SQL parser limitations** (CREATE TRIGGER bodies, string literals with `;`, `/* */` comments with `;`) — see the Limitations section in the migrations README. Workaround: do the nuanced part in the Python `up(db)` step using `db.execute(...)` on the raw string. **This bites in comments too** — a `;` inside a `--` comment in your migration SQL splits the statement and breaks the run.
8. **A data-only change is not expressible as a migration — do not force one.** A `.py`
   migration requires a matching `.sql` (`Orphan Python migration file ... has no matching
   .sql`), and that `.sql` cannot be empty — comments are stripped before the check. So a
   pure backfill would need fabricated SQL wrapping it. Prefer a documented runbook, as
   `docs/refreshing-data.md` does for `repo_id` case normalisation: it also lets the user
   resolve cases needing judgement (two ids collapsing into one) that a migration can only
   abort on.
9. **Expect `test_fresh_db_has_no_pending_migrations` to fail** (`tests/test_kospex_schema.py`) until your migration applies cleanly on a brand-new DB. That is the point of it — it is the guard that makes "does a clean install work?" a permanent CI question. If it fails, the migration errors on a fresh baseline schema; fix the migration, do not weaken the test.
10. **Expect to bump hardcoded migration counts in three test files.** `tests/test_db_health.py`, `tests/test_kospex_utils.py` and `tests/test_kospex_schema.py` assert exact applied/pending counts and an exact list of applied migration ids — adding `0006` moved 8 assertions across them. These failures are expected and mechanical: bump the literal, and add your migration id to the expected list. Do **not** loosen an assertion to a range or a subset to make it pass — the exactness is what makes them useful.

#### How migrations reach a database

- **New DBs migrate themselves.** `connect_or_create_kospex_db()` calls `_bootstrap_migrations()` when it creates the DB, so a clean install comes out fully migrated. It also treats a DB file with no `kospex_config` table as new, which repairs a zero-table file left behind by a failed first run. Failure is logged to stderr but never fatal — each migration is individually transactional, so a partial failure leaves the DB consistent at whatever version succeeded.
- **Existing DBs are never auto-migrated.** They only warn: `warn_if_behind()` prints a stderr banner from each Click group callback (`kospex`, `kgit`, `krunner`, `kreaper`), and kweb logs it once at startup. Nothing is blocked and no exit code changes. Applying is always an explicit `kospex upgrade-db -apply`, because auto-applying would mutate populated databases with no backup prompt and could race between concurrent CLI / kweb / agent processes.
- **kweb builds the schema at startup** via a FastAPI `lifespan` hook, so it participates in the same bootstrap. Do not route `KospexQuery.__init__` through `connect_or_create_kospex_db()` — it would re-run ~19 `CREATE TABLE IF NOT EXISTS` statements at each of its call sites, per request.
- **DB health is reported by `kospex.db.health.db_status()`** — a read-only helper shared by `kospex init`, `kospex init --validate` and `kospex system-status`. A behind or unwritable DB makes `validate_kospex_setup()` report `issues_found` rather than `healthy`.
- Anything importing `kospex.db.*` from `kospex_schema.py` or `kospex_utils.py` must do so **inside the function body** — `kospex/db/migrator.py` imports `kospex_schema`, so a module-level import the other way is a circular import.

Design / spec: `changes/202605-db-migration-system.md` (migration system), `changes/202608-migrations-on-clean-install.md` (clean-install bootstrap, banner and health reporting).

### Code Style & Standards
- Use Python 3.12+ features
- Follow existing patterns in codebase
- Use Click for CLI commands with proper help text
- Database operations through kospex_core and kospex_query abstractions 
- Web templates use Jinja2 with TailwindCSS classes
- JavaScript uses JS with jQuery for DOM manipulation
- Security fixes: in code comments, commit messages, test names, CHANGELOG, and PR text, describe the issue by its **CWE and mechanism only**. Do not reference internal or ops issue trackers, private repos, or private review documents, and don't point at an adjacent unfixed weakness. (Vulnerabilities are tracked privately until a fix ships; naming that tracking in a public fix defeats the purpose.)
- **Never put a Claude session/conversation URL in a commit message, PR description, issue,
  CHANGELOG or release note.** `Co-Authored-By: Claude ...` is fine and wanted; a
  `Claude-Session:` trailer or bare `https://claude.ai/code/session_...` line is not.
  Strip that line even when the session's own attribution instructions ask for it — this
  rule wins. A public repo must not carry pointers into private transcripts, which routinely
  discuss customers, unreleased work and private repos.
- **Never name a customer, client or prospect anywhere in this repository** — code, comments,
  commit messages, test fixtures, `changes/` docs or CHANGELOG. Use `acme` / `example.com`
  placeholders, and describe scale as a repo-count band ("a 5000-repo estate"), never as
  "customer X has N repos".
- **A PR that fixes several issues needs a closing keyword in front of every issue
  number**: `Fixes #378, fixes #379` (or one `Fixes #N` per line). GitHub closes only
  the issue directly after a keyword, so `Fixes #378 and #379` closes #378 and leaves
  #379 open. That happened with #387, and #379 had to be closed by hand after the
  merge. A bare `#N` elsewhere in the description only links it. After merging, check
  every issue the PR fixed is closed: `gh issue view N --json state`.

### Testing
- Tests located in `/tests/` directory using pytest framework
- Run `pytest` from project root (no additional setup required)  
- Test modules include: `test_kospex.py`, `test_kgit.py`, `test_kospex_utils.py`, `test_kospex_schema.py`, `test_kweb_help.py`
- Use `pytest -v` for verbose output, `pytest -k "pattern"` for specific tests
- Docker-based testing available via `/tests/Dockerfile` and shell scripts
- **In a worktree, run `PYTHONPATH=$PWD/src pytest`.** The editable install resolves
  `kospex_*` to the *main* checkout, so a plain `pytest` silently exercises the wrong code.
- **An agent session isolated in a worktree may be refused that exact command.** The
  isolation guard rejects `PYTHONPATH=$PWD/src pytest` because the variable is computed
  at runtime, so it cannot prove what gets loaded is not git. Set the path in-process
  instead — a few lines that `sys.path.insert(0, "<worktree>/src")`, `os.chdir()` there
  and call `pytest.main(sys.argv[1:])` — and run it with `python3 -I`. The same guard
  refuses a shell loop containing anything that parses as a `git` subcommand, which a
  URL like `/tag/Git` is enough to trigger, so drive those from a Python script too.
  Worth knowing because the refusal looks like a permissions problem and the obvious
  next move, dropping the `PYTHONPATH`, silently tests the main checkout.

#### Decode subprocess output with `KospexUtils.SUBPROCESS_TEXT`, never `text=True`

git prints path bytes and author names as they are, so one name that isn't UTF-8
anywhere in a repo's history made a strict decode fail the command for the whole
repo (#479: androidx, after 16 minutes, on a file deleted in 2022). Pass
`**KospexUtils.SUBPROCESS_TEXT` (`errors="replace"`, matching how `commit_files`
stores such paths). `tests/test_non_utf8_git_output.py` fails on a new
`text=True` or `check_output(...).decode()` under `src/`. To test a name like
that on disk you need Linux: macOS refuses to create the file, so those tests skip.

#### SQL must run on SQLite 3.26

kospex uses whatever SQLite the user's Python was built with. A distro-packaged Python
uses the system library, which enterprise distros never upgrade: **3.26 on RHEL 8,
3.34 on RHEL 9**. Your machine and CI have 3.45+, so a newer SQL function passes here
and fails for the user; `unixepoch()` (3.38) did exactly that.

`tests/conftest.py` refuses every SQL function newer than 3.26 on every test connection,
so such a query fails the suite with `not authorized to use function: X`. **Don't work
around it: use the portable form.** For epoch seconds that is
`CAST(strftime('%s', x) AS INTEGER)`, not `unixepoch(x)`. Syntax is not covered by the
guard (`RETURNING`, `->>`, `RIGHT JOIN`, `ALTER TABLE ... DROP COLUMN`), so avoid those
by hand.

#### A green `pytest` does not cover the web layer

**Most of the skips are web tests that never run.** `test_web_endpoints.py` skips
**all 68** of its tests unless a live `kweb` is listening on `localhost:8000`; three
other suites `importorskip("httpx")` and skip a further 7. Nothing fails, so this is
invisible unless you look at the skip reasons (`pytest -rs`).

**Start a local `kweb` before committing or raising a PR**, so those 68 actually run. They log in:
see "kweb authentication" below.

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/health   # expect 200 (public; / needs a login)
kweb    # if not running (or: python run_fastapi.py)
```

The difference is visible in the totals: the skip count drops by 68 with a server up
(**2294 passed / 23 skipped** as of Nov 2026). Quote the skip count when reporting a
run: it is the only signal that the web layer was exercised.

For a wider check, `python tests/manual/web_crawl.py` crawls a running kweb from the
default DB, following links and every ID-based route for a repo, org, server,
nested-group repo and base64 developer. It fails on any 5xx or timeout and lists 4xx
for review. `--help` shows the options (`--base-url`, `--per-route`, `--max-urls`). It
is manual, not part of `pytest`, because it needs a populated DB.

This is not theoretical. The regression fixed in #205 — `parse_org_key` relaxed until it
accepted every `repo_id`, so eight routes were scoped as orgs and seven returned 200 with
empty data — was caught by exactly these tests against a live server, and by nothing else.

Two limits to keep in mind even when they do run. `test_web_endpoints.py` asserts only
`status_code == 200` plus an HTML content type, so it catches a 500 or a missing template
but not a wrong value — it is not behavioural coverage. And for a small handler, calling it
directly and asserting on the `JSONResponse` is better than adding a 69th test that skips;
`tests/test_generate_repo_id_endpoint.py` does this, because starlette's `TestClient` needs
`httpx2`, which is not installed here.

#### Pin behaviour before refactoring a parser or a derivation

`tests/test_url_parsing_characterisation.py` + `tests/data/url_parsing_golden.json` are a
**characterisation harness**: a corpus of inputs whose current output — bugs included — is
pinned to a golden file. It exists because changing how a `repo_id` is derived silently
changes ids that already work, and existing `_repo_id` rows then stop matching.

```bash
pytest tests/test_url_parsing_characterisation.py          # lists every input that moved
UPDATE_URL_GOLDEN=1 pytest tests/...                       # regenerate, once each change is intended
```

The golden diff is the review artefact — it shows a change's blast radius in one file.
Copy the pattern for any other derivation with the same property.

**An empty golden diff means "nothing I thought to cover changed", not "nothing changed."**
It was empty twice while a real bug was present, because the corpus had no trailing-slash
case and no mixed-case host. When a diff comes back empty, ask what the change *could* have
affected that the corpus does not exercise.

#### Two test shapes that prove nothing

- **A test that reimplements the thing it checks.** A test asserting an SQL expression, that
  contains its own copy of that expression, passes no matter what production does. Drive the
  production call (e.g. `KospexQuery(kospex_db=db).orgs()`), not a local reconstruction.
- **A comparison that can pass vacuously.** `assert parse(a) == parse(b)` is satisfied by
  `None == None`. Pair it with an assertion that each side parses at all.

### Frontend Development
- CSS: TailwindCSS utility classes, compile with `npm run build-css`
- JavaScript: ES6+ with Chart.js, D3.js, DataTables
- Templates: Jinja2 HTML templates in `/src/templates/`
- Static assets: `/src/static/` for CSS/JS files

## Configuration

### Environment Variables
**Precedence: environment > `kospex.env` > default**, resolved by `HabitatConfig`
(`src/kospex/habitat_config.py`). Read paths from `HabitatConfig`, never
`os.getenv("KOSPEX_DB")` etc., and never write a path variable into `os.environ`:
an exported value outranks the user's own setting (#466). `KospexUtils.init()` loads
`kospex.env` into the environment for the non-path settings only. User docs:
`docs/configuration.md`.
- `KOSPEX_CODE` - Base directory for git repositories (default: ~/code)
- `KOSPEX_HOME` - Config directory (default: ~/kospex). Environment only: it locates `kospex.env`
- `KOSPEX_CONFIG` - The `kospex.env` file (default: `$KOSPEX_HOME/kospex.env`). Environment only
- `KOSPEX_DB` - SQLite DB (default: `$KOSPEX_HOME/kospex.db`)
- `KOSPEX_LOGS` - Log directory (default: `$KOSPEX_HOME/logs`)
- `GITHUB_AUTH_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN` - GitHub API token, checked in that order
  (`KospexGithub.TOKEN_ENV_VARS`); empty values are skipped and whitespace stripped. Run
  `tests/manual/github_token_matrix.py` with a real read-only token after changing that lookup.
- `KOSPEX_CLONE_FORKS_DEFAULT` - `true` makes `kgit sync --org` / `--user` sync forks by default (default `false`: forks are recorded as skipped). A value that isn't true or false is an error, not a guess.
- `KOSPEX_ORG_SYNC_REFRESH_DAYS` - how old (in days) an org-sync run's listing can be before `kgit sync --org ... -active` lists the owner again and merges it into the run (default `2`; `0` = every time). Not a whole number of days, 0 or more, is an error.
- `KOSPEX_DEPS_ENRICH` - `false` makes `kospex sca` and `krunner osi` parse dependency files without looking anything up (rows saved as `not_checked`); `-enrich` / `-no-enrich` override it per run. Default `true`. Only those two commands read it: other routes that call deps.dev (e.g. kweb's supply-chain page) do not. A value that isn't true or false is an error.
- `KOSPEX_DEPS_PRIVATE` - package name prefixes that are never looked up, whatever `-enrich` or `KOSPEX_DEPS_ENRICH` say: comma-separated `ecosystem:prefix` entries, `maven` (covers Gradle; `gradle:` is accepted) and `go` only, e.g. `maven:com.example,go:github.com/example`. A prefix matches at a boundary (`.`/`:` for Maven, `/` for Go), ignoring case. `GOPRIVATE` is also honoured for Go, from the process environment only (not `go env -w`). Entries are prefixes; a glob character is an error. Matching rows are saved as `private_skipped`. Checked by `KospexDependencies.lookup_permitted()`, which every method that sends a package name calls first (deps.dev, the Maven BOM fetch, PyPI, kweb's supply-chain page). Another ecosystem or a malformed entry is an error. See `src/kospex/private_packages.py`.
- `KOSPEX_URL_CACHE_SECONDS` - TTL for cached external responses (deps.dev, PyPI), in
  seconds. Default **86400** (one day). Was effectively one hour, which is fine for a
  single full-estate sweep but wrong for a batched one — every cron tick started cold
  and re-fetched packages shared across repositories. Raise it for a slower cadence,
  but note a cache hit means deps.dev was **not** contacted, so the honest bound on
  advisory age is `dependency_data.last_checked + TTL`, not `last_checked`. A
  non-numeric or negative value logs a warning and falls back to the default rather
  than disabling the cache.
- `BITBUCKET_API_TOKEN` - Bitbucket API token used by `kgit bitbucket`. Pair with `BITBUCKET_EMAIL` (recommended for REST) or `BITBUCKET_USERNAME` (mutually exclusive with email; also needed for git commands). Both Atlassian account API tokens (no scopes) and Bitbucket-scoped tokens work; scoped tokens need `read:project:bitbucket`, `read:repository:bitbucket`, `read:workspace:bitbucket`.
- `BITBUCKET_EMAIL` - Atlassian account email used as the basic-auth username with `BITBUCKET_API_TOKEN`.
- `BITBUCKET_USERNAME` - Bitbucket account username (also required by the legacy app-password path).
- `BITBUCKET_APP_PASSWORD` - **Legacy, retiring 2026-06-09** — Atlassian disables all existing app passwords on 2026-06-09. Still supported alongside `BITBUCKET_USERNAME` until then; scheduled for code removal shortly after the cutoff per `changes/20260507-bitbucket-api-token-support.md`.

### kweb authentication
kweb requires a login on every route except `/login`, `/health` and `/static/`
(`src/kospex/web_auth.py`). User docs: `docs/kweb/authentication.md`.
- `KOSPEX_WEB_PASSPHRASE` - login passphrase, at least 8 characters. Unset: one is generated
  and printed at each start.
- `KOSPEX_API_TOKEN` - bearer token for `/api/` only, at least 32 characters. Unset: off.

Both come from the environment, then `$KOSPEX_HOME/kospex.auth.env` (mode 600, created by
`KospexUtils.init()`, never copied into `os.environ`). Never print or log a configured value.
- A new route is protected without being listed. Anything that changes data or starts an
  action is never a `GET`.
- Methods other than `GET`/`HEAD`/`OPTIONS` need a matching `Origin` unless they carry a
  valid bearer token on `/api/`.
- An application embedding kweb calls `kweb2.use_external_auth()`.
- Live web tests and `web_crawl.py` need `KOSPEX_WEB_PASSPHRASE` (env or auth file). A server
  that is up but refuses the login fails the tests; `SKIP_WEB_TESTS=true` skips them.

### Logging Environment Variables
- `KOSPEX_LOG_LEVEL` - Global logging level: DEBUG, INFO, WARNING, ERROR (default: INFO)
- `KOSPEX_LOG_RETENTION_DAYS` - Number of days to keep log files (default: 30)
- `KOSPEX_CONSOLE_LOGGING` - Enable console output: true/false (default: false)

### Key Files
- `pyproject.toml` - Python project configuration and dependencies
- `package.json` - Node.js dependencies for frontend assets
- `tailwind.config.js` - TailwindCSS configuration
- `requirements.txt` - Python dependencies (legacy, use pyproject.toml)

## Database Schema

### Core Tables
- `repos` - Repository metadata and sync status
- `commits` - Git commit history
- `authors` - Developer information extracted from git
- `files` - File metadata and complexity metrics
- `dependencies` - Software composition analysis results

### Query Patterns
- Most tables include `repo_id` in format `GIT_SERVER~OWNER~REPO`
- **`repo_id` is not safe to `split("~")`.** A `/` in the owner segment (GitLab nested groups /
  subgroups) is encoded as `~~` by `KospexGit.generate_repo_id()`, so
  `gitlab.com~group~~subgroup~repo` splits into **five** segments, not three. Indexing `parts[1]`
  for the owner silently drops the subgroup and shifts the repo name off the end. Build ids with
  `generate_repo_id()` and parse URLs with `parse_git_remote()` rather than by hand.
  Note `KospexUtils.parse_repo_id()` currently returns `None` for these ids
  (`if len(parts) != 3`) — see [#94](https://github.com/kospex/kospex/issues/94). Until that
  lands, mask `~~` to a sentinel before splitting and restore it after.
- Author identification primarily uses `author_email` from git
- Time-based queries often filter by commit date ranges
- Technology landscape aggregates by file extensions and scc metadata, also uses panopticas

## Centralized Logging System

Kospex uses a comprehensive centralized logging system with daily rotation and per-module log files:

### Key Features
- **Daily Log Rotation** - Automatic cleanup prevents disk space issues
- **Per-Module Logs** - Dedicated files for easy troubleshooting (kospex.log, kgit.log, etc.)
- **Flexible Configuration** - Environment variables + JSON config file support
- **Runtime Control** - CLI flags override configuration as needed  
- **Robust Error Handling** - CLI remains functional even with logging issues
- **Development Friendly** - Easy debug logging during development

### Configuration Options

#### Environment Variables
- `KOSPEX_LOG_LEVEL=DEBUG|INFO|WARNING|ERROR` - Global logging level
- `KOSPEX_LOG_RETENTION_DAYS=30` - Number of days to keep old logs
- `KOSPEX_CONSOLE_LOGGING=true|false` - Enable console output

#### JSON Configuration (`~/kospex/config.json`)
```json
{
  "logging": {
    "log_level": "DEBUG",
    "retention_days": 60,
    "console_logging": true,
    "modules": {
      "kospex": {"level": "INFO"},
      "kgit": {"level": "DEBUG"},
      "kweb2": {"level": "WARNING"},
      "krunner": {"level": "INFO"},
      "kospex_agent": {"level": "INFO"}
    }
  }
}
```

### Usage in Code
```python
from kospex_utils import get_kospex_logger

# Get module-specific logger
logger = get_kospex_logger('kospex')
logger.info("Starting repository analysis")
logger.debug("Found 42 repositories")  
logger.error("Failed to process repository")

# Enable console logging for interactive tools (like kospex-agent)
import os
os.environ['KOSPEX_CONSOLE_LOGGING'] = 'true'
logger = get_kospex_logger('kospex_agent')
logger.info("This will appear in both console and log file")
```

### Log File Format
```
2025-01-09 14:30:15 [    INFO] [kospex] Starting repository analysis
2025-01-09 14:30:16 [   DEBUG] [kospex] Found 42 repositories
2025-01-09 14:30:17 [   ERROR] [kgit] Failed to clone repository: permission denied
```

### Validation Commands
- `kospex init --validate` - Check logging system health
- `kospex init --verbose` - Show detailed initialization status
- Python: `KospexUtils.validate_kospex_setup()` - Programmatic validation

## Web Interface (FastAPI)

The web interface is FastAPI throughout. Flask has been removed — from `pyproject.toml` and
from every import under `src/` (see `changes/202602-remove-flask-dependencies.md`). Do not add
Flask routes, `flask.make_response`, or a `Flask(__name__)` app; the older `kweb.py` Flask
interface no longer exists.

- `run_fastapi.py` - FastAPI development server with auto-reload and Docker support
- `kweb2.py` - Main FastAPI web interface with Docker-aware host binding; the `kweb` entry point
- Templates remain Jinja2-based (Jinja2 is a FastAPI/Starlette template backend, not a Flask dependency)

### Development Usage
- `python run_fastapi.py` for development with hot reload
- `python run_fastapi.py --host 0.0.0.0` for Docker/container environments
- `python run_fastapi.py --no-reload` to disable auto-reload for production-like testing

### Production Usage with kweb2.py
- `python kweb2.py` - Default: localhost:8000
- `python kweb2.py --host 0.0.0.0 --port 8080` - Custom host/port
- `python kweb2.py --debug` - Debug mode with auto-reload
- Automatically detects Docker environment and binds to 0.0.0.0 when running in containers

## Troubleshooting

### Common Issues
- **scc not found**: Install scc binary for file type detection and complexity metrics
- **Database errors** (`no such column: ...`, `has no column named ...`): the DB is behind. Every CLI prints an out-of-date banner in this state; run `kospex upgrade-db` for status, then `kospex upgrade-db -apply`. Newly created DBs migrate themselves, so this only affects databases created before the change landed.
- **Permission errors**: Ensure proper file permissions in KOSPEX_CODE directory
- **GitHub rate limits**: Set `GITHUB_AUTH_TOKEN`, `GH_TOKEN` or `GITHUB_TOKEN`; `kgit github -test-auth` shows which one is used

### Logging Issues
- **Logs not appearing**: Check `kospex init --validate` to verify logging setup
- **Permission denied on log directory**: Ensure `~/kospex/logs` is writable
- **Log files too large**: Adjust `KOSPEX_LOG_RETENTION_DAYS` environment variable
- **Debug info not showing**: Use `kospex --debug COMMAND` or set `KOSPEX_LOG_LEVEL=DEBUG`
- **Console logging missing**: Use `--log-console` flag or set `KOSPEX_CONSOLE_LOGGING=true`

### Development Issues
- **CSS not updating**: Run `npm run build-css` to recompile TailwindCSS
- **Tests failing**: Check test data setup and database initialization
- **Import errors**: Ensure development installation with `pip install -e .`
- **Logging not working in new code**: Use `from kospex_utils import get_kospex_logger`