""" Helper functions for kospex related to SQLite and database operations """
import os
import sqlite3
import sys
from sqlite_utils import Database
import kospex_utils as KospexUtils
from kospex.db.introspect import get_kospex_tables

# Definitions of the kospex DB tables
TBL_BRANCHES = "branches"
TBL_BRANCH_HISTORY = "branch_history"
TBL_COMMITS = "commits"
# Will use the normalised email address from the email_map table
TBL_COMMITS_VIEW = "commits_view"
TBL_COMMIT_FILES = "commit_files"
TBL_COMMIT_METADATA = "commit_metadata"
TBL_EMAIL_MAP = "email_map"
TBL_FILE_METADATA = "file_metadata"
TBL_REPO_HOTSPOTS = "repo_hotspots"
TBL_FILE_HOTSPOTS = "file_hotspots"
TBL_DEPENDENCY_DATA = "dependency_data"
TBL_URL_CACHE = "url_cache"
TBL_KRUNNER = "krunner"
TBL_OBSERVATIONS = "observations"
TBL_REPOS = "repos"
# Experimental tables
TBL_GROUPS = "kospex_groups"
TBL_KOSPEX_CONFIG = "kospex_config"
TBL_DEVELOPER_STATS = "developer_stats"
TBL_SCHEMA_MIGRATIONS = "schema_migrations"
# Not yet implemented
TBL_MAILMAP = "mailmaps"

# package_use vocabulary — free-text DB column, enforced in code only
PACKAGE_USE_DIRECT     = "direct"
PACKAGE_USE_DEV        = "dev"
PACKAGE_USE_PEER       = "peer"
PACKAGE_USE_OPTIONAL   = "optional"
PACKAGE_USE_TRANSITIVE = "transitive"
# A Maven bill of materials (`<scope>import</scope>`): it supplies versions to
# other dependencies and puts nothing on the classpath, so it is not `direct`.
PACKAGE_USE_BOM        = "bom"
# A Gradle version catalog entry (`gradle/libs.versions.toml`): it sets the
# version a build uses, while a build file decides what is used. Its own value
# so build-file rows for the same package don't double the `direct` count.
PACKAGE_USE_VERSION_CATALOG = "version-catalog"

PACKAGE_USE_VALUES = frozenset({
    PACKAGE_USE_DIRECT, PACKAGE_USE_DEV,
    PACKAGE_USE_PEER, PACKAGE_USE_OPTIONAL,
    PACKAGE_USE_TRANSITIVE, PACKAGE_USE_BOM,
    PACKAGE_USE_VERSION_CATALOG,
})

# What to store when no mapping applies. NULL means *unknown*, the same rule
# migration 0009 set for the install-state columns. The alternatives are both
# assertions the manifest did not make: `direct` claims a dependency is used
# directly, and "" is indistinguishable from a parser that produced no value.
PACKAGE_USE_UNKNOWN = None

# dependency_data.resolution for a row saved with enrichment off
# (KOSPEX_DEPS_ENRICH=false or -no-enrich): parsed from the file, never looked
# up. Distinct from every lookup outcome, so a package nobody checked can't
# read as "up to date".
RESOLUTION_NOT_CHECKED = "not_checked"

# dependency_data.resolution for a row whose package name matches
# KOSPEX_DEPS_PRIVATE or GOPRIVATE: never looked up, whatever -enrich says, so
# the name is never sent to a public index. Lookup columns as for not_checked.
RESOLUTION_PRIVATE_SKIPPED = "private_skipped"

# requirements_type, as the parsers report it -> the package_use value stored.
#
# ONE table, imported by both scan paths (`KospexDependencies`, for `sca`, and
# `krunner`, for `osi`). It lives here because each path previously kept its own
# copy "mirroring" the other, and the copies disagreed on the case that mattered:
# a requirements_type neither of them had a key for. `parse_package_json` emits
# "peer" and "optional" and `parse_pyproject_file` emits "optional", none of
# which were mapped, so the fallback decided the stored value -- `direct` on one
# path, "" on the other, for the same file. Two copies cannot be kept in step by
# a comment asking for it.
#
# tests/test_requirements_type_mapping.py reads the parser sources and fails if
# any of them emits a value missing from this table, so a new parser cannot land
# on the fallback unnoticed.
REQ_TO_PACKAGE_USE = {
    "direct": PACKAGE_USE_DIRECT,
    "dev": PACKAGE_USE_DEV,
    "resolved": PACKAGE_USE_TRANSITIVE,
    # go.mod marks transitive modules `// indirect`.
    "indirect": PACKAGE_USE_TRANSITIVE,
    # npm peerDependencies: declared as supplied by the consumer, so explicitly
    # NOT installed by this package. Recording it as `direct` was wrong.
    "peer": PACKAGE_USE_PEER,
    # npm optionalDependencies (install failure tolerated) and PEP 621 extras
    # (installed only when requested). Both are "not unconditionally installed",
    # which is what this value means; `declared_scope` keeps which one it was.
    "optional": PACKAGE_USE_OPTIONAL,
    # pom.xml BOM imports. Counting one as `direct` would add a dependency
    # whose code is never used or shipped.
    "bom": PACKAGE_USE_BOM,
    # Gradle version catalog entries; see PACKAGE_USE_VERSION_CATALOG.
    "version-catalog": PACKAGE_USE_VERSION_CATALOG,
}

# Mapping of table name to create statement is below the create statement definitions in:
# DB_CREATE_STATEMENTS

# KOSPEX_DB_VERSION will be updated every time we updated the schema
KOSPEX_DB_VERSION=2
KOSPEX_DB_VERSION_KEY = "KOSPEX_DB_VERSION_KEY"
# Version 1, we're drawing a line in the sand as of 2025-02-16

# Table data structure inspired by Mergestat sync 'git-commits'
# https://github.com/mergestat/syncs/blob/main/syncs/git-commits/schema.sql
SQL_CREATE_COMMITS = f'''CREATE TABLE IF NOT EXISTS [{TBL_COMMITS}] (
    [hash] TEXT,
    [author_email] TEXT,
    [author_name] TEXT,
    [author_when] TEXT,
    [committer_email] TEXT,
    [committer_name] TEXT,
    [committer_when] TEXT,
    [message] TEXT,
    [parents] INTEGER,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    [_files] INTEGER,       -- number of files changed
    [_cycle_time] INTEGER,   -- time between author and commit in seconds
    PRIMARY KEY(_repo_id,hash)
    )'''

# Table inspired by Mergestat sync 'git-commit-stats'
# https://github.com/mergestat/syncs/blob/main/syncs/git-commit-stats/schema.sql
SQL_CREATE_COMMIT_FILES = f'''CREATE TABLE IF NOT EXISTS [{TBL_COMMIT_FILES}] (
    [hash] TEXT,
    [file_path] TEXT,
    [_ext] TEXT,
    [additions] INTEGER,
    [deletions] INTEGER,
    [committer_when] TEXT,
    [path_change] TEXT,     -- Raw git change path
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    PRIMARY KEY(hash,file_path,_repo_id)
    )'''

# This table will capture additional metadata about the files in the directory
# Initially we're going to use and external tool 'scc' to get the data
SQL_CREATE_FILE_METADATA = f'''CREATE TABLE IF NOT EXISTS [{TBL_FILE_METADATA}] (
    [Language] TEXT,        -- Language detected
    [Provider] TEXT,        -- location of the file (i.e. like file_path in other tables)
    -- Provider used to be Location, this is based on the scc output
    [Filename] TEXT,        -- filename
    [Lines] INTEGER,        -- Number of lines in the file
    [Code] INTEGER,         -- Number of lines of code
    [Comments] INTEGER,     -- Number of lines of comments
    [Blanks] INTEGER,       -- Number of blank lines
    [Complexity] INTEGER,   -- Cyclomatic complexity
    [Bytes] INTEGER,        -- Number of bytes in the file
    [hash] TEXT,            -- hash of the current commit of the repo
    [tech_type] TEXT,       -- type of technology (e.g. 'python', or 'maven').
    [latest] INTEGER,       -- 1 if this is the latest version of the file metadata, 0 otherwise
    [authors] INTEGER,      -- number of authors who've modified this file
    [commits] INTEGER,      -- number of commits that have been made to this file
    [_mtime] INTEGER,       -- last modified time of the file - TODO - may need to remove this
    [committer_when] TEXT,  -- date of last commit
    [_metadata_source] TEXT,-- what tool was used to get the metadata
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    PRIMARY KEY(Provider,hash,_repo_id)
    )'''

# We're going to store the unique repo details separately
SQL_CREATE_REPOS = f'''CREATE TABLE IF NOT EXISTS [{TBL_REPOS}] (
    [_repo_id] TEXT,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [last_sync] TEXT,  -- date of last kospex sync
    [last_seen] TEXT,  -- date of last commit, to be updated by the sync
    [first_seen] TEXT, -- date of first commit, to be updated by the sync
    [git_remote] TEXT, -- URL of the git repo
    [file_path] TEXT,  -- path to the repo on the local filesystem
    PRIMARY KEY(_repo_id)
    )'''

# This table will capture detail some hotspot indicators about a repo
SQL_CREATE_REPO_HOTSPOTS = f'''CREATE TABLE IF NOT EXISTS [{TBL_REPO_HOTSPOTS}] (
        [commits] INTEGER,  -- number of commits
        [authors] INTEGER,  -- number of authors who've committed
        [files] INTEGER,    -- number of distinct files seen
        [loc] INTEGER,      -- lines of code (total)
        [first_seen] TEXT,  -- date of first commit
        [last_seen] TEXT,   -- date of last commit
        [hash] TEXT,        -- hash of the commit
        [_git_server] TEXT,
        [_git_owner] TEXT,
        [_git_repo] TEXT,
        [_repo_id] TEXT,
        PRIMARY KEY(_repo_id,hash)
        )'''

SQL_CREATE_FILE_HOTSPOTS = f'''CREATE TABLE IF NOT EXISTS [{TBL_FILE_HOTSPOTS}] (
    [file_path] TEXT,      -- file path in the repo
    [loc] INTEGER,         -- lines of code (total)
    [commits] INTEGER,     -- number of commits
    [authors] INTEGER,     -- number of authors who've committed
    [hash] TEXT,           -- hash of the commit
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    PRIMARY KEY(file_path,_repo_id,hash)
    )'''

#SQL_CREATE_OBSERVATIONS = f'''CREATE TABLE IF NOT EXISTS [{TBL_OBSERVATIONS}] (
#    [file_path] TEXT,      -- file path in the repo
#    [data] TEXT,           -- Data / output from the command, or line details
#    [line_number] INTEGER, -- line number of the observation, if applicable
#    [observed_at] TEXT,    -- date and time the observation was made
#    [source] TEXT,         -- what tool/function was used to get the metadata,
#    [hash] TEXT,
#    [_git_server] TEXT,
#    [_git_owner] TEXT,
#    [_git_repo] TEXT,
#    [_repo_id] TEXT,
#    PRIMARY KEY(file_path,_repo_id,hash)
#    )'''


# TODO - revist parsing of scc output, and required schema changes
# As of version 3.3.3, the output is:
# Language,Provider,Filename,Lines,Code,Comments,Blanks,Complexity,Bytes,ULOC
# A new ULOC parameter was added, which is not currently in our schema

# We're going to capture additional metadata about the commits
SQL_CREATE_COMMIT_METADATA = f'''CREATE TABLE IF NOT EXISTS [{TBL_COMMIT_METADATA}] (
    [hash] TEXT,        -- hash of the commit
    [name] TEXT,        -- name of the metadata (e.g. 'directory_size')
    [value] TEXT,       -- data point (e.g. '12345' or "High")
    [source] TEXT,      -- what tool was used to get the metadata
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT
    )'''

# This table will store the current branch data for a repository
SQL_CREATE_BRANCHES = f'''CREATE TABLE IF NOT EXISTS [{TBL_BRANCHES}] (
    [count] INTEGER,
    [branch_data] TEXT, -- JSON array of branch names
    [hash] TEXT,        -- hash of the commit
    [_repo_id] TEXT,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [last_sync] TEXT,  -- date of last kospex sync
    [last_seen] TEXT,  -- date of last commit, to be updated by the sync
    PRIMARY KEY(_repo_id)
    )'''

# This table will store the HISTORIC branch data for a repository
SQL_CREATE_BRANCH_HISTORY = f'''CREATE TABLE IF NOT EXISTS [{TBL_BRANCH_HISTORY}] (
    [count] INTEGER,
    [branch_data] TEXT, -- JSON array of branch names
    [hash] TEXT,        -- hash of the commit
    [_repo_id] TEXT,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [last_sync] TEXT,  -- date of last kospex sync
    [last_seen] TEXT,  -- date of last commit, to be updated by the sync
    PRIMARY KEY(_repo_id, hash)
    )'''

# We're going to capture additional data about the dependencies in a file
#SQL_PK_DEPENDENCY_DATA = '''PRIMARY KEY(_repo_id,hash,file_path,package_type,package_name,package_version)'''
SQL_CREATE_DEPENDENCY_DATA = f'''CREATE TABLE IF NOT EXISTS [{TBL_DEPENDENCY_DATA}] (
    [hash] TEXT,                    -- hash of the commit
    [file_path] TEXT,               -- file path in the repo
    [package_type] TEXT,            -- type of package (e.g. 'PyPi', or 'maven')
    [package_name] TEXT,            -- name of the package
    [package_version] TEXT,         -- version of the package
    [package_use] TEXT,             -- free form, most likely direct, development, testing
    [published_at] TEXT,            -- date the package was published
    [advisories] INTEGER,           -- # of security security advisories
    [versions_behind] INTEGER,      -- number of versions behind
    [source_repo] TEXT,             -- URL of the source repo for the package
    [default] TEXT,                 -- If this is the default version to be installed of the package
    [source] TEXT,                  -- what tool was used to get the metadata
    [latest] INTEGER,               -- 1 if this is the entry for this file, package etc, 0 otherwise
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    PRIMARY KEY(_repo_id,hash,file_path,package_type,package_name,package_version)
    )'''
    # TODO - Double check the primary key, this feels execessive
    # Potentially the file_path, hash and package_name would be enough

SQL_CREATE_KRUNNER = f'''CREATE TABLE  IF NOT EXISTS [{TBL_KRUNNER}] (
    [hash] TEXT,        -- hash of the commit
    [file_path] TEXT,   -- file path in the repo
    [format] TEXT,      -- format type e.g. JSON, JSONL, CSV, LINE
    [data] TEXT,        -- Data / output from the command
    [source] TEXT,      -- what tool/function was used to get the metadata
    [command] TEXT,     -- command ran to get the data (optional)
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    PRIMARY KEY(_repo_id,hash,file_path)
    )'''

SQL_CREATE_URL_CACHE = f'''CREATE TABLE IF NOT EXISTS [{TBL_URL_CACHE}] (
    [url] TEXT, -- URL to cache
    [content] TEXT,
    [timestamp] REAL,
    PRIMARY KEY(url)
    )'''

#SQL_CREATE_OBSERVATIONS = f'''CREATE TABLE IF NOT EXISTS [{TBL_OBSERVATIONS}] (
#    [file_path] TEXT,      -- file path in the repo
#    [data] TEXT,           -- Data / output from the command, or line details
#    [line_number] INTEGER, -- line number of the observation, if applicable
#    [observed_at] TEXT,    -- date and time the observation was made
#    [source] TEXT,         -- what tool/function was used to get the metadata,
#    [hash] TEXT,
#    [_git_server] TEXT,
#    [_git_owner] TEXT,
#    [_git_repo] TEXT,
#    [_repo_id] TEXT,
#    PRIMARY KEY(file_path,_repo_id,hash)
#    )'''

SQL_CREATE_OBSERVATIONS = f'''CREATE TABLE  IF NOT EXISTS [{TBL_OBSERVATIONS}] (
    [uuid] TEXT,            -- unique identifier for the observation
    [hash] TEXT,             -- hash of the commit
    [file_path] TEXT,        -- file path in the repo (if applicable, can be repo level)
    [format] TEXT,           -- format type e.g. JSON, JSONL, CSV, LINE
    [data] TEXT,             -- cleaned data / output from the command
    [raw] TEXT,              -- Raw data / output from the command
    [source] TEXT,           -- what tool/function was used to get the metadata
    [observation_key] TEXT,  -- unique identified for the observation e.g. SEMGREP, GREP_TODO
    [observation_type] TEXT, -- should be one of the REPO, FILE
    [line_number] INTEGER,   -- line number in the file (optional)
    [command] TEXT,          -- command ran to get the data (optional)
    [latest] INTEGER,        -- 1 if this is the latest version of the observation, 0 otherwise
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    PRIMARY KEY(_repo_id,hash,file_path,observation_key,latest)
    )'''

# kospex_meta is gone. It was an abandoned first draft of `observations`: added
# 2024-07-27 and never executable, because its PRIMARY KEY named columns the
# table did not declare (originally _repo_id, hash, file_path, observation_key --
# and `observation_key` is an observations column, which is the giveaway). It was
# never read, never written, and never created in any database: the explicit list
# in connect_or_create_kospex_db() always omitted it. Use `observations`.

#SQL_CREATE_KOSPEX_CONFIG = f'''CREATE TABLE IF NOT EXISTS [{TBL_KOSPEX_CONFIG}] (
SQL_CREATE_KOSPEX_CONFIG = f'''CREATE TABLE IF NOT EXISTS [{TBL_KOSPEX_CONFIG}] (
    [format] TEXT,           -- format type e.g. JSON, JSONL, CSV, TEXT, INTEGER, YAML
    [key] TEXT,              -- config item key, similar to a key in a dict
    [value] TEXT,            -- config item value, similar to a value in a dict, format specified in 'format'
    [latest] INTEGER,        -- 1 if this is the latest version of the metadata, 0 otherwise
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [updated_at] DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(key,latest)
    )'''


# Used for querying based on groups
SQL_CREATE_GROUPS = f'''CREATE TABLE  IF NOT EXISTS [{TBL_GROUPS}] (
    [group_name] TEXT,  -- Name of the group
    [git_url] TEXT,     -- repo_url (if applicable) optional (either repo_url or email)
    [email] TEXT,       -- email (if applicable) optional (either repo_url or email),
    [data] TEXT,        -- type of data (e.g. 'git_url', 'email', other)
    [data_type] TEXT,   -- type of data (e.g. 'git_url', 'email', other)
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [_repo_id] TEXT,    -- normalised _repo_id from git_url
    PRIMARY KEY(group_name,_repo_id,email)
    )'''

SQL_CREATE_MAILMAP = f'''CREATE TABLE IF NOT EXISTS [{TBL_MAILMAP}] (
    [file_path] TEXT,      -- file path in the repo (if applicable, can be repo level)
    [proper_name] TEXT,    -- the "correct" name
    [email] TEXT,
    [committer_name] TEXT, -- Name we are correcting
    [committer_email] TEXT,-- Email we are changing from to email
    [created_at] DEFAULT CURRENT_TIMESTAMP,
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,       -- normalised _repo_id from git_url (optional)
    PRIMARY KEY(_repo_id,email,committer_email)
    )'''

SQL_CREATE_EMAIL_MAP = f'''CREATE TABLE IF NOT EXISTS [{TBL_EMAIL_MAP}] (
    [alias_email] TEXT PRIMARY KEY,
    [main_email] TEXT NOT NULL,
    [created_at] TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    [notes] TEXT,
    [source] TEXT -- Where did we get this, CLI, local filesystem, mailmap URL
    )'''

SQL_CREATE_DEVELOPER_STATS = f'''CREATE TABLE IF NOT EXISTS [{TBL_DEVELOPER_STATS}] (
    [author_email] TEXT,        -- developer email (from git commits)
    [total_commits] INTEGER,    -- total commits all time for this repo
    [additions] INTEGER,        -- additions all time
    [deletions] INTEGER,        -- deletions all time
    [unique_files] INTEGER,     -- unique files changed all time
    [pct_all_time] REAL,       -- percentage of total commits all time
    [first_commit] TEXT,        -- date of first commit in this repo
    [last_commit] TEXT,         -- date of most recent commit in this repo
    [commits_last_90_days] INTEGER, -- commits in the last 90 days at time of update
    [additions_90_days] INTEGER, -- additions in the last 90 days at time of update
    [deletions_90_days] INTEGER, -- deletions in the last 90 days at time of update
    [unique_files_90_days] INTEGER,   -- unique files changed in the last 90 days at time of update
    [pct_90_days] REAL,        -- percentage of total commits in the last 90 days at time of update
    [last_update] TEXT,         -- when this row was last computed (sync time)
    [stat_type] TEXT,           -- type of stats (e.g. "ALL_TIME",'daily', 'weekly', 'monthly')
    [from_date] TEXT,           -- date range start for this stat (e.g. "2023-01-01")
    [to_date] TEXT,             -- date range end for this stat (e.g. "2023-01-31")
    [_git_server] TEXT,
    [_git_owner] TEXT,
    [_git_repo] TEXT,
    [_repo_id] TEXT,
    PRIMARY KEY(_repo_id, author_email)
    )'''

SQL_CREATE_SCHEMA_MIGRATIONS = f'''CREATE TABLE IF NOT EXISTS [{TBL_SCHEMA_MIGRATIONS}] (
    [id] TEXT PRIMARY KEY,         -- e.g. '0003_add_repos_size_bytes'
    [sequence] INTEGER NOT NULL,   -- 3 (extracted from prefix)
    [checksum] TEXT NOT NULL,      -- sha256(sql)[:sha256(py)]
    [applied_at] TEXT NOT NULL,    -- ISO 8601 UTC
    [duration_ms] INTEGER,
    [has_python] INTEGER NOT NULL  -- 0 or 1
    )'''



SQL_CREATE_COMMITS_VIEW = f'''
CREATE VIEW IF NOT EXISTS {TBL_COMMITS_VIEW} AS
SELECT
    c.*,
    COALESCE(m.main_email, c.author_email) as canonical_email
FROM {TBL_COMMITS} c
LEFT JOIN {TBL_EMAIL_MAP} m ON c.author_email = m.alias_email;
'''

DB_CREATE_STATEMENTS = {
    TBL_COMMITS: SQL_CREATE_COMMITS,
    TBL_COMMIT_FILES: SQL_CREATE_COMMIT_FILES,
    TBL_COMMIT_METADATA: SQL_CREATE_COMMIT_METADATA,
    TBL_FILE_METADATA: SQL_CREATE_FILE_METADATA,
    TBL_REPO_HOTSPOTS: SQL_CREATE_REPO_HOTSPOTS,
    TBL_DEPENDENCY_DATA: SQL_CREATE_DEPENDENCY_DATA,
    TBL_URL_CACHE: SQL_CREATE_URL_CACHE,
    TBL_KRUNNER: SQL_CREATE_KRUNNER,
    TBL_OBSERVATIONS: SQL_CREATE_OBSERVATIONS,
    TBL_REPOS: SQL_CREATE_REPOS,
    TBL_GROUPS: SQL_CREATE_GROUPS,
    TBL_KOSPEX_CONFIG: SQL_CREATE_KOSPEX_CONFIG,
    TBL_BRANCHES: SQL_CREATE_BRANCHES,
    TBL_BRANCH_HISTORY: SQL_CREATE_BRANCH_HISTORY,
    TBL_COMMITS_VIEW: SQL_CREATE_COMMITS_VIEW,
    TBL_EMAIL_MAP: SQL_CREATE_EMAIL_MAP,
    TBL_DEVELOPER_STATS: SQL_CREATE_DEVELOPER_STATS,
    TBL_SCHEMA_MIGRATIONS: SQL_CREATE_SCHEMA_MIGRATIONS,
}

# Functions for SQLite stuff

def dict_factory(cursor, row):
    """
    Used for returning a dictionary from a sqlite query, instead of an array
    """
    col_names = [col[0] for col in cursor.description]
    return dict(zip(col_names, row))

# What the most recent connect_or_create_kospex_db() call actually did.
#
# `kospex init --validate` cannot simply report "the DB exists" — the
# module-level Kospex() in each CLI runs at import, so the DB has always just
# been created by the time the command body runs. This record lets it report
# what happened instead. See changes/202608-migrations-on-clean-install.md.
LAST_BOOTSTRAP = {
    "created": False,
    # The file was missing, or had no tables, before the call
    "was_empty": False,
    "migrations_applied": 0,
    "migration_error": None,
}


def _bootstrap_migrations(kospex_db):
    """Apply pending migrations to a newly created database.

    Migrator is imported inside the function on purpose: kospex/db/migrator.py
    imports this module, so a module-level import here is a circular import.

    Failure is loud but not fatal. Each migration is individually
    transactional, so a partial failure leaves the DB consistent at whatever
    version succeeded; the caller gets a usable database either way.
    """
    try:
        from kospex.db.migrator import Migrator
        ran = Migrator(kospex_db).apply_pending()
        LAST_BOOTSTRAP["migrations_applied"] = len(ran)
    except Exception as exc:
        LAST_BOOTSTRAP["migration_error"] = str(exc)
        print(
            "\nWARNING: could not apply database migrations to the new database:"
            f"\n  {exc}"
            "\n  The database is usable but may be missing columns."
            "\n  Run `kospex upgrade-db` to see what is pending.\n",
            file=sys.stderr,
        )


def connect_or_create_kospex_db():
    """ Connect to the kospex DB or create it if it doesn't exist """
    db_path = KospexUtils.get_kospex_db_path()
    new_db = not os.path.isfile(db_path)

    kospex_db = Database(db_path)

    # Narrower than new_db below: a populated file without kospex_config is not empty
    was_empty = new_db or not kospex_db.execute(
        "SELECT 1 FROM sqlite_master LIMIT 1").fetchone()

    # WAL lets reading and writing happen together. Set only on a new database:
    # an existing one changes when asked (kospex db journal-mode).
    if was_empty:
        try:
            kospex_db.conn.execute("PRAGMA journal_mode=wal").fetchone()
        except sqlite3.OperationalError:
            pass  # stays in whatever mode SQLite gives it

    # A file with no kospex_config is not a usable database — it is the empty
    # file sqlite leaves behind when something opened a missing DB path (kweb
    # via KospexQuery did exactly this). Treat it as new so it gets the version
    # stamp and the migrations, rather than being stuck unmigrated forever
    # because os.path.isfile() happens to be true.
    #
    # This must be tested BEFORE the CREATE block below, which would create
    # kospex_config itself and defeat the check.
    if not new_db and not kospex_db["kospex_config"].exists():
        new_db = True

    kospex_db.execute(SQL_CREATE_COMMITS)
    kospex_db.execute(SQL_CREATE_COMMIT_FILES)
    kospex_db.execute(SQL_CREATE_COMMIT_METADATA)
    kospex_db.execute(SQL_CREATE_REPO_HOTSPOTS)

    # The following tables only are created if they don't exist
    kospex_db.execute(SQL_CREATE_FILE_METADATA)
    kospex_db.execute(SQL_CREATE_DEPENDENCY_DATA)
    kospex_db.execute(SQL_CREATE_URL_CACHE)
    kospex_db.execute(SQL_CREATE_KRUNNER)
    kospex_db.execute(SQL_CREATE_OBSERVATIONS)
    kospex_db.execute(SQL_CREATE_REPOS)
    kospex_db.execute(SQL_CREATE_GROUPS)
    kospex_db.execute(SQL_CREATE_KOSPEX_CONFIG)

    kospex_db.execute(SQL_CREATE_BRANCHES)
    kospex_db.execute(SQL_CREATE_BRANCH_HISTORY)

    kospex_db.execute(SQL_CREATE_EMAIL_MAP)
    kospex_db.execute(SQL_CREATE_COMMITS_VIEW)
    kospex_db.execute(SQL_CREATE_DEVELOPER_STATS)
    kospex_db.execute(SQL_CREATE_SCHEMA_MIGRATIONS)

    # TODO - look at moving all table creates to "create if not exits"

    LAST_BOOTSTRAP["created"] = new_db
    LAST_BOOTSTRAP["was_empty"] = was_empty
    LAST_BOOTSTRAP["migrations_applied"] = 0
    LAST_BOOTSTRAP["migration_error"] = None

    if new_db:
        # Set the database version
        kospex_db.execute(
            f"INSERT INTO {TBL_KOSPEX_CONFIG} (key, value, format, latest) VALUES (?, ?, ?, ?)",
            [KOSPEX_DB_VERSION_KEY, str(KOSPEX_DB_VERSION), 'INTEGER', 1]
        )
        _bootstrap_migrations(kospex_db)

    return kospex_db

def drop_table(table):
    """ Drop a table from the DB """
    db = connect_or_create_kospex_db()
    if table in get_kospex_tables(db):
        db.execute(f"DROP TABLE IF EXISTS [{table}]")
        print(f"Dropped table '{table}', if it existed")
    else:
        print(f"Invalid table '{table}', not a known Kospex table")


def array_to_db_tags(tags):
    """
    Take an array like ['pip', 'Python', 'dependencies']
    and return a string like |pip|Python|dependencies|
    """
    if tags is None:
        return None

    return "|" + "|".join(tags) + "|"


def db_tags_to_array(db_tags):
    """
    Take a tags string like |pip|Python|dependencies|
    and return an array like ['pip', 'Python', 'dependencies']
    """
    if db_tags is None:
        return None

    grouped = db_tags.strip('|')
    tags = grouped.split('|')
    return tags

def build_file_metadata_rows(files, commit_map, scc_metrics=None, git_hash=None):
    """
    Build exactly one current-state file_metadata row per file, merging the
    three sources that previously produced two divergent rows per file:

      - panopticas walk (``files``): dict keyed by path, each value carrying
        Location/Provider, Language, tech_type (list), Filename and the _git_*
        fields (get_repo_files already ran add_git_to_dict).
      - per-file last commit (``commit_map``): ``{path: {"hash", "committer_when"}}``
        from KospexQuery.latest_commit_file_map().
      - ``scc_metrics`` (optional): ``{path: {Lines, Code, Comments, Blanks,
        Complexity, Bytes}}`` for the files scc could analyse.

    ``hash`` is the file's own last-commit hash (so an unchanged file keeps a
    stable primary key across syncs); it falls back to ``git_hash`` (repo HEAD)
    only when a file has no commit entry (e.g. uncommitted). ``latest=1`` on
    every row. Returns rows ready for upsert_all(pk=[Provider, hash, _repo_id]).
    """
    scc_metrics = scc_metrics or {}
    git_fields = ("_git_server", "_git_owner", "_git_repo", "_repo_id")
    scc_cols = ("Lines", "Code", "Comments", "Blanks", "Complexity", "Bytes")

    rows = []
    for meta in files.values():
        provider = meta.get("Provider", meta.get("Location"))
        row = {
            "Provider": provider,
            "Filename": meta.get("Filename"),
            "Language": meta.get("Language"),
            "tech_type": array_to_db_tags(meta.get("tech_type")),
            "latest": 1,
        }
        for gk in git_fields:
            if gk in meta:
                row[gk] = meta[gk]

        commit = commit_map.get(provider)
        if commit:
            row["hash"] = commit.get("hash")
            row["committer_when"] = commit.get("committer_when")
        else:
            row["hash"] = git_hash

        metrics = scc_metrics.get(provider)
        if metrics:
            for col in scc_cols:
                if col in metrics:
                    row[col] = metrics[col]

        rows.append(row)

    return rows


def metadata_rows_from_repo_files(files):
    """
    This function takes a dict (file_path) to dict (file details)
    and returns a list of dicts suitable for an upsert
    into the TBL_FILE_METADATA table
    """

    rows = []

    keys_to_keep = ['Provider', 'Filename', 'hash', 'Latest', 'Language', 'committer_when', 'tech_type',
        '_git_server',
        '_git_owner',
        '_git_repo',
        '_repo_id']

    for inner_dict in files.values():
        if 'Location' in inner_dict:
            inner_dict['Provider'] = inner_dict.pop('Location')
        inner_dict['Latest'] = 1
        inner_dict['tech_type'] = array_to_db_tags(inner_dict.get('tech_type'))

    for inner_dict in files.values():
        filtered_dict = {}
        for key in keys_to_keep:
            if key in inner_dict:  # Only include the key if it exists
                filtered_dict[key] = inner_dict[key]
                rows.append(filtered_dict)
        #print(filtered_dict)

    return rows
