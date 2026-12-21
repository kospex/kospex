"""Use case queries for the kospex DB"""

import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

import panopticas as Panopticas
import requests
from sqlite_utils import Database

import kospex_schema as KospexSchema
import kospex_utils as KospexUtils
from kospex.db.introspect import get_kospex_tables
from kospex_observation import Observation
from kospex_utils import KospexTimer

log = KospexUtils.get_kospex_logger("kospex_query")

# Default TTL for cached external responses (deps.dev, PyPI), in seconds.
#
# One day, not the one hour this used to be. An hour is enough for a single
# full-estate sweep, which finishes inside the window and so reuses the packages
# shared between repositories. It is wrong for a batched sweep -- `krunner osi`
# run from cron across hours or days -- where every tick starts cold and
# re-fetches the same packages. A 167-repo estate issues 6,381 lookups for 4,853
# distinct package+version pairs, and that duplication rises with estate size as
# repositories converge on shared internal standards.
#
# A day rather than a week because a cache hit means kospex did NOT contact
# deps.dev: `dependency_data.last_checked` then attests "evaluated", not
# "fetched", so the honest bound on advisory age is `last_checked + TTL`. A day
# keeps that bound defensible while capturing the cross-repo reuse within any
# one day's batches. Deployments on a slower cadence can trade more freshness
# for less traffic via KOSPEX_URL_CACHE_SECONDS.
DEFAULT_URL_CACHE_SECONDS = 86400


def url_cache_seconds():
    """The configured TTL for cached external responses.

    Read per call, not at import, so a process can be reconfigured and so tests
    can set it. A non-numeric or negative value falls back to the default rather
    than disabling the cache, which would silently turn every run into a full
    re-fetch of the estate.
    """
    raw = os.environ.get("KOSPEX_URL_CACHE_SECONDS")
    if raw is None:
        return DEFAULT_URL_CACHE_SECONDS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        log.warning("KOSPEX_URL_CACHE_SECONDS=%r is not an integer, using %s",
                    raw, DEFAULT_URL_CACHE_SECONDS)
        return DEFAULT_URL_CACHE_SECONDS
    if value < 0:
        log.warning("KOSPEX_URL_CACHE_SECONDS=%r is negative, using %s",
                    raw, DEFAULT_URL_CACHE_SECONDS)
        return DEFAULT_URL_CACHE_SECONDS
    return value

# A commit is authorship unless it is a *clean* merge — one that only combines
# work already credited to the branch commits. A merge that carries content of
# its own (a conflict resolution, a file added while merging) exists in no
# parent and is real work by the merger, so it counts.
#
# `parents` is NULL for commits synced before #164, and NULL <= 1 is NULL, which
# is falsy in a WHERE and falls to the ELSE of a CASE. The `_files` clause
# carries those rows, so both clauses are needed for as long as any pre-#164
# data remains. The pair also degrades correctly on a mixed estate, since it is
# evaluated per row. See #170.
AUTHORSHIP_COMMIT = "(parents <= 1 OR _files > 0)"


def _org_key_parts(org_key):
    """(git_server, org) from an org_key, or raise ValueError.

    Goes through parse_org_key so a nested org -- a GitLab group/subgroup or an
    ADO organisation/project, encoded as '~~' -- works. Hand-splitting on '~'
    and requiring exactly two parts rejected every one of them.

    The org is returned DECODED (a real '/'), because that is what the
    _git_owner column holds.
    """
    parsed = KospexUtils.parse_org_key(org_key)
    if not parsed:
        raise ValueError("org_key must be of the form <server>~<owner>")
    return parsed["git_server"], parsed["org"]


def retired_tags():
    """Tags panopticas has renamed or dropped, mapped to the replacement or None.

    From panopticas.get_deprecated_tags(), less its changes of case
    (`eslint` -> `ESLint`). Those are the same tag to kospex: where_tag()
    compares case-insensitively and SQLite's LIKE matches either spelling, so
    listing them as retired would only show a tag beside itself.
    """
    return {
        old: new for old, new in Panopticas.get_deprecated_tags().items()
        if new is None or old.lower() != new.lower()
    }


def retired_tag_replacement(tag):
    """(True, replacement) if tag is a retired panopticas tag, else (False, None).

    Case-insensitive, like where_tag(). The replacement is None for a tag
    panopticas dropped outright.
    """
    for old, new in retired_tags().items():
        if old.lower() == tag.lower():
            return True, new
    return False, None


class KospexQuery:
    """kospex database query functionality"""

    def __init__(self, kospex_db=None):
        # Initialize the kospex environment
        KospexUtils.init()
        self.kospex_db = kospex_db or Database(KospexUtils.get_kospex_db_path())
        # External HTTP requests this instance has actually made, as opposed to
        # served from url_cache. The difference is the cache earning its keep, and
        # it is the term that drives wall-clock time -- a cache hit costs
        # microseconds, a fetch costs a round trip. Read as a delta around a unit
        # of work; see kospex.osi_run_log.
        self.url_fetches = 0
        # Called with no arguments for each such request, so a long run can show
        # that it is working. Never called for a cache hit.
        self.on_fetch = None
        # The outcome of the latest url_request_with_status call, for callers
        # whose path to it discards the status (release_list() -> first_release()).
        # last_url_error is the requests exception when no HTTP response came
        # back at all -- TLS verification, DNS, refused, timeout, proxy -- and
        # None otherwise. Without it, a failed connection is indistinguishable
        # from "deps.dev has no record of this package".
        self.last_url_status = None
        self.last_url_error = None
        # Every such failure this instance has seen: {exception class name:
        # (count, first exception)}. last_url_error is reset on each request, so
        # a batch (sca FILE, krunner osi) reads this at the end to say why rows
        # are lookup_error -- every lookup failing TLS verification behind a
        # proxy otherwise looked like an ordinary run.
        self.url_failures = {}

    def get_kospex_db_version(self):
        """
        Return the KOSPEX_DB_VERSION stored in the KOSPEX_CONFIG table
        """
        version_sql = (
            f"SELECT value FROM {KospexSchema.TBL_KOSPEX_CONFIG} where key = ? AND latest = 1"
        )
        data = next(self.kospex_db.query(version_sql, [KospexSchema.KOSPEX_DB_VERSION_KEY]), None)
        version = None
        if data:
            try:
                version = int(data["value"])
            except (ValueError, TypeError):
                version = 0

        return version

    def summary(self, days=None, repo_id=None, org_key=None):
        """
        Provide a summary of the known repositories.
        """
        # Used to hold the date value calculated from days
        from_date = None
        data = {}  # Hold the data, should be a list of authors, commiters, total orgs

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.select_raw("COUNT(DISTINCT(_repo_id)) as repos")
        kd.select_as("count(*)", "commits")
        kd.select_raw("COUNT(DISTINCT(LOWER(author_email))) as authors")
        kd.select_raw("COUNT(DISTINCT(LOWER(committer_email))) as committers")
        kd.select_raw("COUNT(DISTINCT(_git_server)) as servers")

        if days:
            from_date = KospexUtils.days_ago_iso_date(days)
            kd.where("committer_when", ">", from_date)

        if repo_id:
            kd.where("_repo_id", "=", repo_id)

        if org_key:
            kd.where_org_key(org_key)

        results = kd.execute()
        if results:
            data = results[0]

        # TODO - need to add params to orgs
        orgs = self.orgs()
        if results:
            data["orgs"] = len(orgs)

        return data

    def create_memory_kospex_query(self, table_names):
        """
        Return an in memory db kospex_query object
        with the specified tables
        """

        memory_db = Database(memory=True)
        physical_db_path = KospexUtils.get_kospex_db_path()

        # Attach the physical database
        memory_db.execute(f"ATTACH DATABASE '{physical_db_path}' AS disk_db")

        # Copy each table using direct SQL (much faster than row-by-row)
        for table in table_names:
            memory_db.execute(f"CREATE TABLE {table} AS SELECT * FROM disk_db.{table}")

        # Detach the database
        memory_db.execute("DETACH DATABASE disk_db")

        # for table in table_names:
        #     if table in self.kospex_db.table_names():
        #         memory_db[table].insert_all(self.kospex_db[table].rows, alter=True)

        return KospexQuery(kospex_db=memory_db)

    def repo_summary(self, repo_id):
        """Provide a summary of the known repositories."""
        summary_sql = """SELECT count(distinct(_repo_id)) 'repos', count(*) 'commits',
        count(distinct(author_email)) 'authors', count(distinct(committer_email)) 'committers'
        FROM commits
        WHERE _repo_id = ?
        """
        data = next(self.kospex_db.query(summary_sql, [repo_id]), None)
        return data

    def server_summary(self, id=None):
        """
        Provide a summary of the known servers.
        """
        params = []
        if id:
            params.append(id)
            where_clause = "WHERE _git_server = ?"
        else:
            where_clause = ""

        summary_sql = f"""SELECT _git_server, count(distinct(_repo_id)) 'repos',
        count(distinct(author_email)) 'developers'
        FROM commits
        {where_clause}
        GROUP BY _git_server
        """
        log.debug("server_summary SQL: %s params: %s", summary_sql, params)
        data = []
        for row in self.kospex_db.query(summary_sql, params):
            data.append(row)
        return data

    def tech_landscape(self, repo_id=None, org_key=None):
        """Calculate the technology landscape."""

        where_clause = ""
        params = []
        if repo_id:
            where_clause += "AND _repo_id = ? "
            params.append(repo_id)

        # TODO - clean this up and make more generic for use in other queries
        if org_key:
            server, org = _org_key_parts(org_key)
            params.append(server)
            params.append(org)
            where_clause += "AND _git_server = ? AND _git_owner = ?"

        summary_sql = f"""SELECT Language, count(*) 'count', count(distinct(_repo_id)) 'repos'
        FROM file_metadata
        WHERE latest = 1 {where_clause}
        GROUP BY Language
        ORDER BY count DESC
        """

        data = []

        # if repo_id:
        #    for row in self.kospex_db.query(summary_sql, params):
        #        data.append(row)
        # else:
        for row in self.kospex_db.query(summary_sql, params):
            data.append(row)

        return data

    def repos_with_tech(self, tech, org_key=None):
        """Find repos with the given technology, optionally within one org."""

        params = []
        params.append(tech)

        org_clause = ""
        if org_key:
            server, org = _org_key_parts(org_key)
            params.extend([server, org])
            org_clause = "AND _git_server = ? AND _git_owner = ?"

        summary_sql = f"""SELECT _repo_id, _git_server, _git_owner, _git_repo, count(*) 'count'
        FROM file_metadata
        WHERE Language = ? AND latest = 1 {org_clause}
        GROUP BY _repo_id
        ORDER BY count DESC
        """
        data = []

        for row in self.kospex_db.query(summary_sql, params):
            data.append(row)

        return data

    def repos_with_tag(self, tag, org_key=None):
        """Find repos with the given panopticas tag, and how many files carry it.

        The tag counterpart of repos_with_tech(), which filters `Language`. The
        two are not interchangeable: panopticas tags from the *filename*, so an
        `AI`-tagged CLAUDE.md is Language Markdown, and 9 names (`Go`,
        `Python`, `JavaScript`, `C#` ...) exist as both a Language and a tag
        with different meanings. Hence a separate method rather than a fallback.

        Raises ValueError, via where_tag(), for a tag panopticas does not
        define -- callers should treat that as a bad request, not as a repo
        list that happens to be empty.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_FILE_METADATA)
        kd.select("_repo_id", "_git_server", "_git_owner", "_git_repo")
        kd.select_as("count(*)", "count")
        kd.where("latest", "=", 1)
        kd.where_tag(tag)
        if org_key:
            kd.where_org_key(org_key)
        kd.group_by("_repo_id")
        kd.order_by("count")

        return kd.execute()

    def repos_with_file_metadata(self, org_key=None):
        """Every repository we have current file metadata for, with its size.

        The universe for any "which repositories are missing X?" question.
        Deliberately not the `repos` table: a repository we have never
        collected file metadata for cannot be said to be missing a tagged
        file -- "we have not looked" is a different finding from "it is not
        there", and reporting the two the same way would put false entries in
        a compliance list.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_FILE_METADATA)
        kd.select("_repo_id", "_git_server", "_git_owner", "_git_repo")
        kd.select_as("count(*)", "count")
        kd.where("latest", "=", 1)
        if org_key:
            server, org = _org_key_parts(org_key)
            kd.where("_git_server", "=", server)
            kd.where("_git_owner", "=", org)
        kd.group_by("_repo_id")
        kd.order_by("count")

        return kd.execute()

    def count_repos_with_file_metadata(self, org_key=None):
        """How many repositories repos_with_file_metadata() would return.

        Its own query because the count is wanted on the tag listing, where
        the full list is not -- 24 ms against ~500k rows versus 31 ms, and no
        rows to carry.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_FILE_METADATA)
        # select_as cannot express count(DISTINCT x): its validator rejects the
        # argument for the space, and then drops the column silently.
        kd.select_raw("count(DISTINCT _repo_id) AS count")
        kd.where("latest", "=", 1)
        if org_key:
            server, org = _org_key_parts(org_key)
            kd.where("_git_server", "=", server)
            kd.where("_git_owner", "=", org)

        rows = kd.execute()

        return rows[0]["count"] if rows else 0

    def repos_without_tag(self, tag, org_key=None):
        """Repositories with current file metadata and no file carrying the tag.

        The negative of repos_with_tag(), for adoption questions -- which
        repositories have no Dependabot file, no licence, no workflow.

        Computed as a set difference rather than a HAVING clause so that
        where_tag() stays the only place a tag is matched; writing the LIKE by
        hand here would duplicate its escaping and could drift from it. The
        cost of that choice is 14 ms (107 vs 93) on ~500k rows.

        `count` is the repository's total current file count, not a count of
        tagged files, which would be zero for every row. It is the context for
        whether a missing file matters.
        """
        tagged = {row["_repo_id"]
                  for row in self.repos_with_tag(tag, org_key=org_key)}

        return [row for row in self.repos_with_file_metadata(org_key=org_key)
                if row["_repo_id"] not in tagged]

    def has_tech(self, tech):
        """Whether any current file has this Language.

        There is no vocabulary to validate a Language against -- `scc` reports
        whatever it reports -- so "nothing current has it" is the only signal
        available that a name is a typo rather than a real technology this
        estate happens to lack. The file drill-down needs that answer without
        pulling a repository list.

        LIMIT 1 rather than a count: a Language that is present stops at the
        first row, and only an absent one pays for the scan.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_FILE_METADATA)
        kd.select_raw("1 AS present")
        kd.where("Language", "=", tech)
        kd.where("latest", "=", 1)
        kd.limit(1)

        return bool(kd.execute())

    def repos_without_tech(self, tech, org_key=None):
        """Repositories with current file metadata and no file of that Language.

        The Language counterpart of repos_without_tag(), sharing the same
        universe -- `Language` and `tech_type` are columns of the same table,
        so "repositories we have looked at" means the same thing for both.

        Raises ValueError when no current file anywhere has the Language.
        Unlike a tag there is no vocabulary to validate against, so an unseen
        name is indistinguishable from a typo -- and its complement is *every*
        repository, which would render a confident list of repositories
        "missing" something that does not exist. Callers should treat it as a
        bad request.
        """
        present = {row["_repo_id"] for row in self.repos_with_tech(tech)}

        if not present:
            raise ValueError(
                f"No current file has the technology '{tech}'")

        return [row for row in self.repos_with_file_metadata(org_key=org_key)
                if row["_repo_id"] not in present]

    def repo_files_by_tag(self, tag, repo_id=None):
        """Grab the files carrying a panopticas tag, optionally in one repo.

        The reverse direction of repos_with_tag(), and the tag counterpart of
        repo_files(). Returns the same columns repo_files() does, so the file
        listing renders either without knowing which it was given.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_FILE_METADATA)
        kd.select("_repo_id", "_git_server", "_git_owner", "_git_repo",
                  "Provider", "Filename", "committer_when", "Language",
                  "tech_type", "hash", "Lines", "latest")
        kd.where("latest", "=", 1)
        kd.where_tag(tag)

        if repo_id:
            kd.where("_repo_id", "=", repo_id)

        return kd.execute()

    def repo_files(self, tech=None, repo_id=None):
        """Grab files by metadata type for a given repo_id."""

        where_clause = ""

        params = []
        if tech:
            where_clause += "AND Language = ? "
            params.append(tech)

        if repo_id:
            where_clause += "AND _repo_id = ?"
            params.append(repo_id)

        summary_sql = f"""SELECT _repo_id, _git_server, _git_owner, _git_repo,
        Provider, Filename, committer_when, Language, tech_type, hash, Lines, latest
        FROM file_metadata
        WHERE latest = 1 {where_clause}
        """
        data = []

        for row in self.kospex_db.query(summary_sql, params):
            data.append(row)

        return data

    def get_last_commit_file(self, repo_id, file_path):
        """
        Get the last commit for a given file path in a repository.
        """
        sql = """SELECT _repo_id, _git_server, _git_owner, _git_repo,
        file_path, committer_when
        FROM commit_files
        WHERE _repo_id = ? AND file_path = ?
        ORDER BY CAST(strftime('%s', committer_when) AS INTEGER) DESC LIMIT 1
        """
        params = [repo_id, file_path]
        data = next(self.kospex_db.query(sql, params), None)

        return data

    def file_last_commit(self, repo_id, file_path):
        """The latest commit that changed one file: when it was committed, and by
        and for whom. None when no synced commit changed it.

        file_metadata holds each file's own last-commit hash, so this is two index
        lookups. commit_files has no index on a path, so a search there reads the
        whole table. A file with no commit of its own is recorded against the
        repo's HEAD; the commit_files join drops those rather than name HEAD."""
        sql = f"""
        SELECT c.hash, c.committer_when, c.author_email, c.committer_email
        FROM {KospexSchema.TBL_FILE_METADATA} fm
        JOIN {KospexSchema.TBL_COMMITS} c ON c._repo_id = fm._repo_id AND c.hash = fm.hash
        JOIN {KospexSchema.TBL_COMMIT_FILES} cf
          ON cf._repo_id = fm._repo_id AND cf.hash = fm.hash AND cf.file_path = fm.Provider
        WHERE fm._repo_id = ? AND fm.Provider = ? AND fm.latest = 1
        """
        return next(self.kospex_db.query(sql, [repo_id, file_path]), None)

    def _apply_request_scope(self, kd, request_id, supports=("repo_id", "org_key", "server")):
        """Apply the scope in request_id to kd, or raise if it cannot be honoured.

        A falsy request_id means "no scope requested" -- return everything. That
        is deliberate and krunner relies on it.

        A request_id carrying a scope this query does not support is a different
        thing entirely, and must NOT fall through to an unscoped query. It
        previously printed an error and continued, so /osi/ and /dependencies/
        given a base64 author_email returned the whole table -- 852 rows on a
        111-repo database, identical to no scope at all (#158).

        Note this is why set_params_by_id() is not the fix: it filters to the
        scopes it knows and silently ignores the rest, which is the same
        widening in a different place.
        """
        if not request_id:
            return

        if "repo_id" in supports and (repo_id := request_id.get("repo_id")):
            kd.where("_repo_id", "=", repo_id)
        elif "org_key" in supports and (org_key := request_id.get("org_key")):
            kd.where_org_key(org_key)
        elif "server" in supports and (server := request_id.get("server")):
            kd.where("_git_server", "=", server)
        else:
            raise ValueError(
                f"cannot scope this query by {sorted(request_id)} "
                f"-- supported scopes are {sorted(supports)}"
            )

    def get_dependency_files(self, request_id=None):
        """
        Get the dependency for the given scope.
        """

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_FILE_METADATA)
        kd.where("latest", "=", 1)
        self._apply_request_scope(kd, request_id)

        kd.where("tech_type", "LIKE", "%|dependencies|%")

        results = kd.execute()

        return results

    def get_dependencies(self, request_id=None, file_path=None):
        """
        Get the individual dependencies for the given scope,
        optionally narrowed to a single dependency file.
        """

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_DEPENDENCY_DATA)
        # Only current rows; save_dependencies() demotes superseded rows to
        # latest=0 so this filter no longer double-counts old versions.
        kd.where("latest", "=", 1)

        self._apply_request_scope(kd, request_id)

        if file_path:
            kd.where("file_path", "=", file_path)

        results = kd.execute()

        return results

    def _current_dependency_rows(self, request_id, ecosystem, column=None, value=None):
        """latest=1 dependency rows of one ecosystem in scope, optionally
        narrowed to column = value."""
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_DEPENDENCY_DATA)
        kd.where("latest", "=", 1)
        kd.where("package_type", "=", ecosystem)
        if column:
            kd.where(column, "=", value)
        self._apply_request_scope(kd, request_id)
        return kd.execute()

    def _deleted_files(self, repo_ids):
        """(repo_id, path) of files that have file_metadata records, none of them
        current. dependency_data rows of a deleted file keep latest=1 (#290).
        A file with no record at all is not reported: it may have been saved
        with `kospex sca -save`."""
        sql = (f"SELECT Provider FROM {KospexSchema.TBL_FILE_METADATA} WHERE _repo_id = ? "
               "GROUP BY Provider HAVING SUM(CASE WHEN latest = 1 THEN 1 ELSE 0 END) = 0")
        return {(repo_id, row["Provider"])
                for repo_id in repo_ids
                for row in self.kospex_db.query(sql, [repo_id])}

    def _deleted_files_in(self, repo_ids):
        """Same answer as _deleted_files, from one query over file_metadata instead
        of one per repository (0.6 s, not 1.6 s, for 315 repositories). A few
        repositories are quicker one at a time than scanning the whole table."""
        wanted = set(repo_ids)
        if len(wanted) <= 20:
            return self._deleted_files(wanted)
        sql = (f"SELECT _repo_id, Provider FROM {KospexSchema.TBL_FILE_METADATA} "
               "GROUP BY _repo_id, Provider "
               "HAVING SUM(CASE WHEN latest = 1 THEN 1 ELSE 0 END) = 0")
        return {(row["_repo_id"], row["Provider"])
                for row in self.kospex_db.query(sql) if row["_repo_id"] in wanted}

    def package_inventory(self, request_id):
        """Every current dependency row in scope, with only the columns the package
        counting rules read. Rows from deleted files are left out, as in
        package_rows()."""
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_DEPENDENCY_DATA)
        kd.select("_repo_id", "file_path", "package_type", "package_name",
                  "package_version", "resolved_version", "version_kind",
                  "version_operator", "package_use")
        kd.where("latest", "=", 1)
        self._apply_request_scope(kd, request_id)
        rows = kd.execute()
        deleted = self._deleted_files_in({row["_repo_id"] for row in rows})
        return [row for row in rows if (row["_repo_id"], row["file_path"]) not in deleted]

    def package_rows(self, request_id, ecosystem, name):
        """Every current dependency row that is a use of one package in scope:
        any spelling of the name, npm aliases of it and first-party references.
        Rows from deleted files are left out.
        """
        from kospex.package_summary import normalise_name, row_package_name

        wanted = normalise_name(ecosystem, name)
        # dependency_data has no index on the name and a large ecosystem, so
        # narrow in SQL rather than reading every row.
        if ecosystem in ("pypi", "nuget"):
            kd = KospexData(self.kospex_db)
            kd.from_table(KospexSchema.TBL_DEPENDENCY_DATA)
            kd.select("package_name")
            kd.where("latest", "=", 1)
            kd.where("package_type", "=", ecosystem)
            kd.group_by("package_name")
            self._apply_request_scope(kd, request_id)
            spellings = [r["package_name"] for r in kd.execute()
                         if normalise_name(ecosystem, r["package_name"]) == wanted]
        else:
            spellings = [name]

        rows = []
        for spelling in spellings:
            rows += self._current_dependency_rows(request_id, ecosystem,
                                                  "package_name", spelling)
        if ecosystem == "npm":
            rows += self._current_dependency_rows(request_id, ecosystem,
                                                  "version_kind", "alias")

        unique = {}
        for row in rows:
            if normalise_name(ecosystem, row_package_name(row)) == wanted:
                key = (row["_repo_id"], row["hash"], row["file_path"],
                       row["package_name"], row["package_version"])
                unique[key] = row
        deleted = self._deleted_files({row["_repo_id"] for row in unique.values()})
        return sorted(
            (r for r in unique.values() if (r["_repo_id"], r["file_path"]) not in deleted),
            key=lambda r: (r["_repo_id"] or "", r["file_path"] or "", r["package_name"] or ""))

    def extraction_outcomes(self, request_id=None):
        """{repo_id: {file_path: outcome}} from each repository's latest
        OSI_EXTRACTION record.

        Narrowed in SQL only for a repository scope: the _git_* columns are left
        unset on these records for nested-group repositories, so filtering on
        them would report their files as never examined. Callers look up the
        repositories of files already in scope.
        """
        from kospex.osi_queue import OBSERVATION_KEY

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_OBSERVATIONS)
        kd.select("_repo_id", "data")
        kd.where("observation_key", "=", OBSERVATION_KEY)
        kd.where("latest", "=", 1)
        if request_id:
            # Refuses an unsupported scope, as every other query here does.
            probe = KospexData(self.kospex_db)
            self._apply_request_scope(probe, request_id)
            if repo_id := request_id.get("repo_id"):
                kd.where("_repo_id", "=", repo_id)
        return {row["_repo_id"]: json.loads(row["data"]) if row["data"] else {}
                for row in kd.execute()}

    def looked_up_dependencies(self, request_id=None):
        """How many current dependency rows in scope carry a lookup, and when
        the most recent was made: {"rows": n, "last_checked": str or None}.
        Rows parsed with lookups off have no last_checked, so they never count.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_DEPENDENCY_DATA)
        # COUNT and MAX of a column both skip NULLs.
        kd.select_as("COUNT(last_checked)", "rows")
        kd.select_as("MAX(last_checked)", "last_checked")
        kd.where("latest", "=", 1)

        self._apply_request_scope(kd, request_id)

        (summary,) = kd.execute()
        return summary

    def looked_up_dependency_names(self, request_id=None):
        """Each package in current dependency rows in scope that carries a
        lookup: [{"package_type", "package_name", "rows", "last_checked"}].
        Grouped by name, so a caller can match names against a rule SQL can't
        express (KOSPEX_DEPS_PRIVATE, GOPRIVATE) without reading every row.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_DEPENDENCY_DATA)
        kd.select("package_type", "package_name")
        kd.select_as("COUNT(*)", "rows")
        kd.select_as("MAX(last_checked)", "last_checked")
        kd.where("latest", "=", 1)
        # Excludes NULL as IS NOT NULL would; where() has no IS operator.
        kd.where("last_checked", ">", "")
        kd.group_by("package_type", "package_name")

        self._apply_request_scope(kd, request_id)

        return kd.execute()

    def extracted_dependency_file_keys(self, request_id=None):
        """Return the set of (repo_id, file_path) that have extracted dependency
        rows (latest=1) in dependency_data, scoped like get_dependencies. Used by
        /osi/ to mark which discovered files kospex has actually parsed."""
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_DEPENDENCY_DATA)
        kd.select("_repo_id", "file_path")
        kd.where("latest", "=", 1)
        kd.group_by("_repo_id", "file_path")

        if request_id:
            if repo_id := request_id.get("repo_id"):
                kd.where("_repo_id", "=", repo_id)
            elif org_key := request_id.get("org_key"):
                kd.where_org_key(org_key)
            elif server := request_id.get("server"):
                kd.where("_git_server", "=", server)

        return {(row["_repo_id"], row["file_path"]) for row in kd.execute()}

    def get_email_maps(self, alias=None, email=None):
        """
        Get the email maps for the given scope.
        If no parameters are passed, return all email maps.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_EMAIL_MAP)

        if alias:
            kd.where("alias_email", "=", alias)

        if email:
            kd.where("main_email", "=", email)

        results = kd.execute()

        return results

    def get_orphans(self, id=None, active_in="estate", is_bot=None):
        """Orphan rows for a web scope (id: params from KospexWeb.get_id_params).

        The same rule and rows as `kospex orphans` (kospex.orphans.report), so
        the page and the CLI agree.
        """
        from kospex import orphans as KospexOrphans
        import kospex.authorship as KospexAuthorship

        repos = self.repos_table(id_params=id or None)
        return KospexOrphans.report(
            self, list(repos), repos, is_bot or KospexAuthorship.bot_checker(),
            active_in=active_in)

    def repos_by_author(self, author_email):
        """Find repos for the given author_email."""

        summary_sql = """SELECT _repo_id, count(*) 'commits', strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') 'last_commit', strftime('%Y-%m-%dT%H:%M:%SZ', MIN(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') 'first_commit'
        FROM commits
        WHERE LOWER(author_email) = ?
        GROUP BY _repo_id
        ORDER BY commits DESC
        """
        data = []

        for row in self.kospex_db.query(summary_sql, [author_email.lower()]):
            row["last_seen"] = KospexUtils.days_ago(row["last_commit"])
            days_between = KospexUtils.days_between_datetimes(
                row["first_commit"], row["last_commit"]
            )
            if days_between > 0:
                row["years_active"] = f"{days_between / 365:.3f}"
            else:
                row["days_between"] = 0
            data.append(row)

        return data

    def get_repo_sync_data(self, limit=None):
        """
        Get the sync and last commit data for repositories from the "repos" table.
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.select("*")
        # kd.set_params_by_id(id)
        if limit:
            kd.limit(limit)

        # [_repo_id] TEXT,
        # [_git_server] TEXT,
        # [_git_owner] TEXT,
        # [_git_repo] TEXT,
        # [created_at] DEFAULT CURRENT_TIMESTAMP,
        # [last_sync] TEXT,  -- date of last kospex sync
        # [last_seen] TEXT,  -- date of last commit, to be updated by the sync
        # [first_seen] TEXT, -- date of first commit, to be updated by the sync
        # [git_remote] TEXT, -- URL of the git repo
        # [file_path] TEXT,  -- path to the repo on the local filesystem
        # PRIMARY KEY(_repo_id)
        #
        results = kd.execute()

        for row in results:
            row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            row["status"] = KospexUtils.development_status(row["last_commit"])

        return results

    def repos2(self, id=None):
        """
        Provide a summary of the known repositories.
        """

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.set_params_by_id(id)

        kd.select_as("count(*)", "commits")
        kd.select_earliest_date("committer_when", "first_commit")
        kd.select_latest_date("committer_when", "last_commit")

        # TODO = Fix this COUNT DISTINCT so it works as a "select_as"
        kd.select_raw("COUNT(DISTINCT(author_email)) as authors")
        kd.select_raw("COUNT(DISTINCT(committer_email)) as committers")

        kd.select_git_details()

        kd.group_by("_repo_id")
        kd.order_by("_repo_id")

        results = kd.execute()

        for row in results:
            row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            row["status"] = KospexUtils.development_status(row["last_commit"])

        return results

    def repos(self, org_key=None, server=None, repo_id=None, id=None):
        """Provide a summary of the known repositories."""
        params = []
        where = ""

        # TODO - clean this up and make more generic for use in other queries
        if org_key:
            server, org = _org_key_parts(org_key)
            params.append(server)
            params.append(org)
            where = "WHERE _git_server = ? AND _git_owner = ?"
        elif repo_id:
            where = "WHERE _repo_id = ?"
            params.append(repo_id)
        elif server:
            where = "WHERE _git_server = ?"
            params.append(server)

        summary_sql = f"""SELECT _repo_id, _git_server, _git_owner, _git_repo, count(*) 'commits',
        count(distinct(author_email)) 'authors', count(distinct(committer_email)) 'committers',
        strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') 'last_commit'
        FROM commits {where}
        GROUP BY _repo_id
        ORDER BY _repo_id
        """

        data = []
        for row in self.kospex_db.query(summary_sql, params):
            data.append(row)

        for row in data:
            row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            row["status"] = KospexUtils.development_status(row["last_commit"])

        return data

    def repo_summaries(self, org_key=None, server=None, repo_id=None):
        """The rows repos() returns, with the per-author figures from developer_stats.

        Committers are not in developer_stats, so they are counted from commits,
        which also decides which repos are listed. A repo whose stats are missing
        or out of date has its other figures read from commits too.
        """
        where, params = "", []
        if org_key:
            where = "WHERE _git_server = ? AND _git_owner = ?"
            params = list(_org_key_parts(org_key))
        elif server:
            where = "WHERE _git_server = ?"
            params = [server]
        elif repo_id:
            where = "WHERE _repo_id = ?"
            params = [repo_id]

        data = list(self.kospex_db.query(
            f"""SELECT _repo_id, _git_server, _git_owner, _git_repo,
            COUNT(DISTINCT(committer_email)) AS committers
            FROM {KospexSchema.TBL_COMMITS} {where}
            GROUP BY _repo_id
            ORDER BY _repo_id""",
            params,
        ))
        scope = {key: value for key, value in
                 (("org_key", org_key), ("server", server), ("repo_id", repo_id)) if value}
        source, source_params = self._developer_source(
            scope, True, "author_email", None, datetime.now(timezone.utc))
        # last_commit is always UTC 'Z' text, so MAX over strings is MAX over time
        stats = {row["_repo_id"]: row for row in self.kospex_db.query(
            f"""WITH source AS ({source})
            SELECT repo AS _repo_id, SUM(commits) AS commits,
            COUNT(email) AS authors, MAX(last_commit) AS last_commit
            FROM source GROUP BY repo""",
            source_params,
        )}
        for row in data:
            row.update(stats.get(row["_repo_id"], {}))
            row["days_ago"] = KospexUtils.days_ago(row.get("last_commit"))
            row["status"] = KospexUtils.development_status(row.get("last_commit"))
        return data

    def active_devs_from_stats(self, days=90):
        """{repo_id: authors with a commit in the last 'days'}, from developer_stats.

        Counts last_commit against a cutoff taken now. commits_last_90_days is
        as of when the row was built, so it is not used. A repo whose stats are
        missing or out of date is counted from commits. A repo with nobody
        active is left out.
        """
        source, params = self._developer_source(
            {}, True, "author_email", None, datetime.now(timezone.utc))
        sql = f"""WITH source AS ({source})
            SELECT repo, COUNT(email) FROM source
            WHERE julianday(last_commit) > julianday(?)
            GROUP BY repo"""
        found = self.kospex_db.execute(
            sql, params + [KospexUtils.days_ago_iso_date(days)]).fetchall()
        return {repo: count for repo, count in found if count}

    def orgs(self):
        """Provide a summary of the known orgs."""
        summary_sql = """SELECT _git_server, _git_owner, count(*) 'commits',
        COUNT(DISTINCT(_git_repo)) AS repos,
        COUNT(DISTINCT(LOWER(author_email))) 'authors', COUNT(DISTINCT(LOWER(committer_email))) 'committers',
        strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') 'last_commit', _git_server || "~" || REPLACE(_git_owner, '/', '~~') AS org_key
        FROM commits
        GROUP BY _git_server, _git_owner
        ORDER BY commits DESC
        """
        data = []
        for row in self.kospex_db.query(summary_sql):
            row["org"] = row["_git_owner"]
            row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            data.append(row)

        return data

    def commit(self, repo_id, commit_hash):
        """Get a specific commit by repo_id and commit hash."""
        summary_sql = """SELECT _repo_id as repo_id, hash, author_when, author_name,
        author_email, committer_when, committer_name, committer_email, _cycle_time, _files as files
        FROM commits
        WHERE _repo_id = ? AND hash = ?
        """
        data = next(self.kospex_db.query(summary_sql, [repo_id, commit_hash]), None)
        return data

    def commit_files(self, repo_id, commit_hash):
        """Get the files for a specific commit by repo_id and commit hash."""
        summary_sql = """SELECT _repo_id as repo_id, hash, file_path, additions, deletions
        FROM commit_files
        WHERE _repo_id = ? AND hash = ?
        """
        data = []
        for row in self.kospex_db.query(summary_sql, [repo_id, commit_hash]):
            data.append(row)

        return data

    def get_commit_files(self, repo_id=None):
        """
        Get all commit files based on criteria
        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMIT_FILES)
        if repo_id:
            kd.where("_repo_id", "=", repo_id)

        return kd.execute()

    def latest_commit_file_map(self, repo_id):
        """
        Return each file's last commit for a repo as a single-pass map:

            {file_path: {"hash": <hash>, "committer_when": <date>}}

        "Latest" = the row with the greatest committer_when (matching the prior
        per-file `ORDER BY committer_when DESC LIMIT 1` lookup). Built with one
        windowed query over commit_files instead of a query (or git command)
        per file — O(commit_files) once, then O(1) lookups by the caller.

        Single-branch assumption: this ranks a file's commits purely by
        committer_when across everything in commit_files. Sync currently ingests
        only the default branch, so that is correct. When we sync all branches
        (git log --all), commit_files will hold commits from every branch and a
        file's "latest" could resolve to a commit on a branch that is NOT in the
        checked-out (default) tree that file_metadata snapshots — so this must
        then be scoped to the default-branch ancestry. See
        changes/202606-file-metadata-single-row.md.
        """
        sql = f"""
        SELECT file_path, hash, committer_when FROM (
            SELECT file_path, hash, committer_when,
                   ROW_NUMBER() OVER (
                       PARTITION BY file_path ORDER BY CAST(strftime('%s', committer_when) AS INTEGER) DESC
                   ) AS rn
            FROM {KospexSchema.TBL_COMMIT_FILES}
            WHERE _repo_id = ?
        ) WHERE rn = 1
        """
        result = {}
        for row in self.kospex_db.query(sql, [repo_id]):
            result[row["file_path"]] = {
                "hash": row["hash"],
                "committer_when": row["committer_when"],
            }
        return result

    def set_repo_last_fetch(self, repo_id, when=None):
        """Record when a repo's local clone was last refreshed from its remote.

        when: ISO timestamp string; defaults to now (local tz, second precision).
        """
        if when is None:
            when = datetime.now(timezone.utc).astimezone().replace(
                microsecond=0).isoformat()
        self.kospex_db.execute(
            f"UPDATE {KospexSchema.TBL_REPOS} SET last_fetch = ? WHERE _repo_id = ?",
            [when, repo_id],
        )
        self.kospex_db.conn.commit()
        return when

    def get_file_collaborators(self, repo_id, file_path):
        """
        Get the author committer states dependencies for the given repo_id and file_path.
        This is used to find the collaborators for a specific file in a repository.
        """

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.select("author_email")
        kd.select("author_when")
        kd.select("committer_email")
        kd.select("committer_when")
        kd.select("hash")
        kd.where("_repo_id", "=", repo_id)
        kd.where_commit_filename(repo_id, file_path)
        results = kd.execute()

        return results

    def commits(
        self,
        repo_id=None,
        before=None,
        after=None,
        limit=None,
        hash=None,
        author_email=None,
        committer_email=None,
        request_id=None,
    ):
        """Provide a summary of the known repositories.

        request_id scopes the query by tilde count:
            - 0 tildes (e.g. 'github.com')           → server
            - 1 tilde  (e.g. 'github.com~kospex')    → org_key
            - 2 tildes (e.g. 'github.com~kospex~kospex') → full repo_id
        """
        summary_sql = """SELECT _repo_id, hash, author_when, author_name,
        author_email, committer_when, committer_name, committer_email, _files
        FROM commits
        WHERE 1=1
        """
        # TODO - this was generated by CoPilot, need to test it, but looks interesting
        params = []

        if repo_id:
            summary_sql += " AND _repo_id = ?"
            params.append(repo_id)

        if request_id:
            tildes = request_id.count("~")
            if tildes == 0:
                summary_sql += " AND _git_server = ?"
                params.append(request_id)
            elif tildes == 1:
                summary_sql += " AND (_git_server || '~' || REPLACE(_git_owner, '/', '~~')) = ?"
                params.append(request_id)
            else:
                summary_sql += " AND _repo_id = ?"
                params.append(request_id)

        if before:
            summary_sql += " AND committer_when < ?"
            params.append(before)

        if after:
            summary_sql += " AND committer_when > ?"
            params.append(after)

        if hash:
            summary_sql += " AND hash = ?"
            params.append(hash)

        if author_email:
            summary_sql += " AND author_email = ?"
            # TODO - space to + replacement is due to Github giving 123+gh-username@users...
            # Need to think of a more elegant solution
            params.append(author_email.replace(" ", "+"))

        if committer_email:
            summary_sql += " AND committer_email = ?"
            # TODO - space to + replacement is due to Github giving 123+gh-username@users...
            # Need to think of a more elegant solution
            params.append(committer_email.replace(" ", "+"))

        summary_sql += " ORDER BY CAST(strftime('%s', committer_when) AS INTEGER) DESC"

        if limit:
            summary_sql += " LIMIT ?"
            params.append(limit)

        # print(f"SQL: {summary_sql}")

        data = []
        for row in self.kospex_db.query(summary_sql, params):
            data.append(row)

        return data

    def commit_history(self, repo_id: str, group_by: str = 'year', fill_gaps: bool = False):
        """
        Get commit counts grouped by year or month for a repository.

        Args:
            repo_id: Repository identifier
            group_by: 'year' or 'month' for grouping (default: 'year')
            fill_gaps: if True, include every period between the first and
                last commit, with commit_count 0 where there were none, so a
                chart shows quiet stretches instead of closing them up

        Returns:
            List of dictionaries with time period and commit count

        Example:
            >>> kq = KospexQuery()
            >>> kq.commit_history('github.com~owner~repo', 'year')
            [{'year': '2023', 'commit_count': 145}, {'year': '2024', 'commit_count': 203}]
        """
        if group_by == 'month':
            time_format = '%Y-%m'
            time_field = 'month'
        else:  # year
            time_format = '%Y'
            time_field = 'year'

        sql = f"""
            SELECT
                strftime('{time_format}', committer_when) AS {time_field},
                COUNT(*) AS commit_count
            FROM commits
            WHERE _repo_id = ?
            GROUP BY {time_field}
            ORDER BY {time_field}
        """

        data = []
        for row in self.kospex_db.query(sql, [repo_id]):
            data.append(row)

        if fill_gaps:
            data = self._fill_period_gaps(data, time_field)

        return data

    @staticmethod
    def _fill_period_gaps(data, time_field):
        """Insert zero-count rows for periods missing between the first and last.

        Rows whose period is NULL (no parseable committer_when) are dropped,
        since they have no place on a timeline.
        """
        counts = {row[time_field]: row["commit_count"] for row in data if row[time_field]}
        if not counts:
            return []

        periods = sorted(counts)
        filled = []
        if time_field == 'month':
            year, month = (int(x) for x in periods[0].split('-'))
            end = tuple(int(x) for x in periods[-1].split('-'))
            while (year, month) <= end:
                key = f"{year:04d}-{month:02d}"
                filled.append({time_field: key, "commit_count": counts.get(key, 0)})
                month += 1
                if month > 12:
                    year, month = year + 1, 1
        else:
            for year in range(int(periods[0]), int(periods[-1]) + 1):
                key = f"{year:04d}"
                filled.append({time_field: key, "commit_count": counts.get(key, 0)})
        return filled

    def active_devs(self, days=90, org=False, org_key=None):
        """Look for distinct developers in the last 'days'"""
        from_date = KospexUtils.days_ago_iso_date(days)
        repos = {}
        # TODO implement org_key

        summary_sql = """SELECT _repo_id, count(distinct(author_email)) 'devs'
        FROM commits
        WHERE committer_when > ?
        GROUP BY _repo_id
        """

        if org:
            summary_sql = """SELECT _git_server, _git_owner, count(distinct(author_email)) 'devs',
            _git_server || "~" || REPLACE(_git_owner, '/', '~~') AS org_key
            FROM commits
            WHERE committer_when > ?
            GROUP BY _git_server, _git_owner
            """

        data = self.kospex_db.query(summary_sql, (from_date,))
        for row in data:
            if org:
                repos[row["org_key"]] = row["devs"]
            else:
                repos[row["_repo_id"]] = row["devs"]

        return repos

    @KospexUtils.timer(logger=log)
    def developers(
        self, org_key=None, repo_id=None, server=None, days=None, to_date=None, from_date=None
    ):
        """

        days means commits in the last 'X' days, based on the committer_when
        after_date means commits after 'X' date, based on the committer_when
        before_date means commits before 'X' date, based on the committer_when

        Return a list of developers (based on author_email) with meta data
            author_email AS author
            first_commit
            last_commit
            days_active
            status

        """

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        # kd.select_as("DISTINCT(author_email)", "author")
        # kd.select_as("DISTINCT(LOWER(author_email))", "author")
        kd.select_raw("DISTINCT(LOWER(author_email)) as author")
        kd.select_earliest_date("committer_when", "first_commit")
        kd.select_latest_date("committer_when", "last_commit")
        kd.select_as("count(*)", "commits")

        kd.group_by("author")

        # TODO - Think if we want to sanity check
        # There should only be one of repo_id, org_key or server used

        if to_date:
            kd.where("committer_when", "<", to_date)

        if from_date:
            kd.where("committer_when", ">", from_date)

        if days:
            from_date = KospexUtils.days_ago_iso_date(days)
            kd.where("committer_when", ">", from_date)

        if repo_id:
            kd.where("_repo_id", "=", repo_id)

        if org_key:
            kd.where_org_key(org_key)

        if server:
            kd.where("_git_server", "=", server)

        results = kd.execute()

        for i in results:
            i["status"] = KospexUtils.development_status(i["last_commit"])
            i["tenure"] = KospexUtils.days_between_datetimes(
                i["first_commit"], i["last_commit"], min_one=True
            )
            i["years_active"] = round(i["tenure"] / 365, 2) if i["tenure"] else 0

        return results

    def active_developer_set(self, days=90):
        """Look for distinct developers in the last 'days'"""
        from_date = KospexUtils.days_ago_iso_date(days)
        devs = set()
        summary_sql = """SELECT distinct(author_email)
        FROM commits
        WHERE committer_when > ?
        """
        data = self.kospex_db.query(summary_sql, (from_date,))
        for row in data:
            devs.add(row["author_email"])

        return set(devs)

    def get_collabs(self, repo_id=None):
        """
        Get the author committer states dependencies for the given repo_id.
        """

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        # kd.select_raw("DISTINCT(author_email) as author_email")
        # kd.select_raw("DISTINCT(committer_email) as committer_email")
        kd.select("author_email")
        kd.select("committer_email")
        kd.select_as("count(*)", "commits")
        kd.where("_repo_id", "=", repo_id)
        kd.group_by("author_email")
        kd.group_by("committer_email")
        results = kd.execute()

        return results

    def get_activity_stats(self, params=None):
        """
        Return stats about all, server, org or repos
            first_commit,
            last_commit,
            days_active,
            years_active,
            authors (distinct author_email),
            committers (distinct committer_email),
            commits

        """
        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.select_as("count(*)", "commits")
        kd.select_earliest_date("committer_when", "first_commit")
        kd.select_latest_date("committer_when", "last_commit")
        kd.select_raw("COUNT(DISTINCT(_repo_id)) as repos")
        kd.select_raw("COUNT(DISTINCT(LOWER(author_email))) as authors")

        if params:
            kd.set_params_by_id(params)

        kresults = kd.execute()

        # Process the day calculations

        data = {}

        if kresults:
            data = kresults[0]
            # An aggregate returns one row even when nothing matches, with
            # commits = 0 and NULL first/last commit, so guard on the count,
            # not on the row. (#206)
            if data["commits"]:
                data["days_active"] = KospexUtils.days_between_datetimes(
                    data["first_commit"], data["last_commit"], min_one=True
                )
                data["years_active"] = round(data["days_active"] / 365, 2)
            else:
                data["days_active"] = 0
                data["years_active"] = 0

        return data

    def scope_exists(self, params=None):
        """
        True if the repo_id, org_key or server in params has at least one row
        in the repos table. No scope ("all repositories") always exists, as does
        an author_email scope, which is not a repos-table key.
        """
        params = params or {}
        if not any(params.get(key) for key in ("repo_id", "org_key", "server")):
            return True

        # where_org_key raises on a malformed org_key; it can't match a repo.
        org_key = params.get("org_key")
        if org_key and not KospexUtils.parse_org_key(org_key):
            return False

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_REPOS)
        kd.select_as("count(*)", "repos")
        kd.set_params_by_id(params)
        return bool(kd.execute()[0]["repos"])

    @KospexUtils.timer(logger=log)
    def authors(self, days=None, org_key=None, request_id=None, repo_id=None):
        """
        Provide a summary of authors in the known repositories.
        days: Number of days ago to query from, e.g. 90 is last 90 days
        org_key: Organization key to filter by (e.g. github.com~kospex)
        repo_id: Repository to filter by (e.g. github.com~kospex~kospex)
        """
        return self._commit_people("author_email", days, org_key, repo_id)

    def committers(self, days=None, org_key=None, repo_id=None):
        """
        The committer counterpart of authors(): one row per committer_email.

        A committer is whoever applied the commit, which is often not who wrote
        it (a merge button, Gerrit, an automerger), so this is a different list
        from authors(): across one estate, 79,929 authors but 26,504 committers.
        """
        return self._commit_people("committer_email", days, org_key, repo_id)

    def _commit_people(self, column, days, org_key, repo_id):
        """Group commits by a lower-cased email column, with the same filters."""
        if column not in ("author_email", "committer_email"):
            raise ValueError(f"not an email column: {column}")

        # Used to hold the date value calculated from days
        from_date = None

        kd = KospexData(self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.select_raw(f"DISTINCT(LOWER({column})) as {column}")
        kd.select_as("count(*)", "commits")
        kd.select_raw("COUNT(DISTINCT(_repo_id)) as repos")
        kd.select_earliest_date("committer_when", "first_commit")
        kd.select_latest_date("committer_when", "last_commit")
        kd.group_by(column)

        if days:
            from_date = KospexUtils.days_ago_iso_date(days)
            kd.where("committer_when", ">", from_date)

        if repo_id:
            kd.where("_repo_id", "=", repo_id)

        if org_key:
            kd.where_org_key(org_key)

        kresults = kd.execute()
        for row in kresults:
            row["last_seen"] = KospexUtils.days_ago(row["last_commit"])

        return kresults

    def active_devs_by_repo(self, repo_id, days=90):
        """Look for distinct developers in the last X 'days'"""
        from_date = KospexUtils.days_ago_iso_date(days)
        summary_sql = """SELECT distinct(LOWER(author_email)) AS 'author_email', count(*) AS 'commits',
        strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') AS 'last_commit', count(distinct(_repo_id)) AS 'repos'
        FROM commits
        WHERE committer_when > ? AND _repo_id = ?
        GROUP BY LOWER(author_email)
        ORDER BY commits DESC
        """
        results = []
        data = self.kospex_db.query(summary_sql, (from_date, repo_id))
        for row in data:
            row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            row["last_seen"] = row["days_ago"]
            results.append(row)
        # return data[0]['devs']
        return results

    def authors_by_repo(self, repo_id):
        """Provide a summary of authors in the provided repo."""
        summary_sql = """SELECT LOWER(author_email) as author_email, count(*) 'commits', strftime('%Y-%m-%dT%H:%M:%SZ', MIN(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') 'first_commit',
        strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') 'last_commit'
        FROM commits
        WHERE _repo_id = ?
        GROUP BY LOWER(author_email)
        ORDER BY commits DESC
        """
        data = self.kospex_db.query(summary_sql, [repo_id])
        results = {}

        for row in data:
            if row["last_commit"]:
                row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            # row['days_ago'] = KospexUtils.days_ago(row['last_commit'])
            results[row["author_email"]] = row

        return results

    def commit_ranges(self, repo_id=None, org_key=None):
        """Get the range of commits for a repo"""
        where_clause = ""

        # this boolean lets us know if we have set a where yet
        where = False
        params = []

        if repo_id:
            where_clause = "WHERE _repo_id = ?"
            where = True
            params.append(repo_id)

        if org_key:
            try:
                server, org = _org_key_parts(org_key)
            except ValueError as exc:
                log.warning("commit_ranges: %s", exc)
                return None
            params.append(server)
            params.append(org)

            if where:
                where_clause += " AND _git_server = ? AND _git_owner = ?"
            else:
                where = True
                where_clause = "WHERE _git_server = ? AND _git_owner = ?"

            # where_clause += "AND _git_server = ? AND _git_owner = ?"

        sql = f"""
        WITH DateCategories AS (
        SELECT
            CASE
                WHEN julianday(committer_when) >= julianday('now') - 90 THEN 'active'
                WHEN julianday(committer_when) >= julianday('now') - 180 AND
                julianday(committer_when) < julianday('now') - 90 THEN 'aging'
                WHEN julianday(committer_when) >= julianday('now') - 365 AND
                julianday(committer_when) < julianday('now') - 180 THEN 'stale'
                ELSE 'unmaintained'
            END AS date_category
        FROM commits
        {where_clause}
        )

        SELECT date_category, COUNT(*) as row_count
        FROM DateCategories
        GROUP BY date_category;"""

        ages = {"active": 0, "aging": 0, "stale": 0, "unmaintained": 0}

        data = self.kospex_db.query(sql, params)
        for row in data:
            ages[row["date_category"]] = row["row_count"]
        return ages

    def author_summary(self, repo_id):
        """Provide a summary of authors for repositories."""
        summary_sql = """SELECT author_email, count(*) 'commits', strftime('%Y-%m-%dT%H:%M:%SZ', MIN(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') 'first_commit',
        strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') 'last_commit'
        FROM commits
        WHERE _repo_id = ?
        GROUP BY author_email
        ORDER BY commits DESC
        """
        data = self.kospex_db.query(summary_sql, [repo_id])
        results = []

        for row in data:
            if row["last_commit"]:
                row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            # row['days_ago'] = KospexUtils.days_ago(row['last_commit'])
            results.append(row)

        return results

    def email_domains(self, repo_id=None, days=None):
        """Provide a summary of email domains for repositories."""
        where_clause = ""
        params = []

        if repo_id:
            where_clause = " WHERE _repo_id = ? "
            params.append(repo_id)

        if days:
            from_date = KospexUtils.days_ago_iso_date(days)
            params.append(from_date)
            if repo_id:
                where_clause += " AND committer_when >= ?"
            else:
                where_clause += " Where committer_when >= ?"

        # All time across every repo needs only the distinct addresses, which
        # developer_stats already holds (one row per repo and author): ~100k
        # rows instead of a scan of every commit. A window or one repo needs
        # commit dates, so those still read commits.
        table = "commits"
        if not repo_id and not days:
            table = KospexSchema.TBL_DEVELOPER_STATS

        summary_sql = f"""SELECT substr(author_email, instr(author_email, '@') + 1) as domain,
        COUNT(DISTINCT author_email) 'addresses'
        FROM {table}
        {where_clause}
        GROUP BY domain
        ORDER BY addresses DESC
        """
        data = self.kospex_db.query(summary_sql, params)
        results = []

        for row in data:
            results.append(row)

        return results

    def domain_authors(self, domain, days=None):
        """Every author address at one email domain, with commit totals.

        The domain is matched exactly as email_domains() groups it (the text
        after the first "@"), so a row there always has a matching list here.
        All time reads developer_stats; a window reads commits.
        """
        domain_sql = "substr(author_email, instr(author_email, '@') + 1) = ?"
        if days:
            sql = f"""SELECT author_email, COUNT(*) 'commits',
            COUNT(DISTINCT _repo_id) 'repos',
            MAX(committer_when) 'last_commit'
            FROM commits
            WHERE {domain_sql} AND committer_when >= ?
            GROUP BY author_email
            ORDER BY commits DESC"""
            params = [domain, KospexUtils.days_ago_iso_date(days)]
        else:
            sql = f"""SELECT author_email, SUM(total_commits) 'commits',
            COUNT(DISTINCT _repo_id) 'repos',
            MAX(last_commit) 'last_commit'
            FROM {KospexSchema.TBL_DEVELOPER_STATS}
            WHERE {domain_sql}
            GROUP BY author_email
            ORDER BY commits DESC"""
            params = [domain]
        return list(self.kospex_db.query(sql, params))

    def file_metadata(self, repo_id):
        """Provide a summary of file metadata for repositories."""
        params = []
        params.append(repo_id)

        sql = """SELECT Provider, filename, Lines, Code, Complexity, Language
        FROM file_metadata
        WHERE _repo_id = ? AND latest = 1
        """
        metadata = {}
        data = self.kospex_db.query(sql, params)
        for row in data:
            metadata[row["Provider"]] = row

        return metadata

    def hotspots(self, repo_id):
        """Provide hotspot analysis for a repo."""
        params = []
        params.append(repo_id)

        # We're going to need a few lookups
        # Potentially we could do this in a nasty join, but it's easier to read this way

        # We need the Lines of code per file as a proxy for complexity (scc gives us complexity too)
        # We'll get this as a dict so we can look up the file_path which will be Location in scc
        metadata = self.file_metadata(repo_id)

        # we need the number of distinct authors per file as well as the number of commits per file
        sql = """SELECT DISTINCT(file_path) as file_path, count(*) 'commits',
        COUNT(DISTINCT(c.author_email)) 'authors'
        FROM commit_files cf, commits c
        WHERE cf._repo_id = ? AND cf._repo_id = c._repo_id AND cf.hash = c.hash
        GROUP BY file_path
        ORDER BY commits DESC
        """
        data = self.kospex_db.query(sql, params)
        results = []

        for row in data:
            meta = metadata.get(row["file_path"], {})
            # Not in the current file metadata: deleted, or renamed away. None
            # when there is no metadata at all, so it can't be told.
            row["deleted"] = row["file_path"] not in metadata if metadata else None
            if meta:
                row["Lines"] = meta.get("Lines", 0)
                row["Code"] = meta.get("Code")
                row["Complexity"] = meta.get("Complexity", 0)
                row["Language"] = meta.get("Language", 0)
            else:
                log.debug("hotspots: no metadata for %s", row["file_path"])
            # row['lines'] = metadata[row['file_path']]['Lines']
            results.append(row)

        return results

    def url_request_with_status(self, url, cache=None, timeout=10, headers=None):
        """Make a request to a URL, and use the cached version if less than [cache] seconds.

        Returns a (content, status) tuple: status is 200 on a cache hit or fresh
        success, the HTTP status on an HTTP error, or None on a network/timeout
        error. 200 responses are cached; failures are not.

        cache=None (the default) uses url_cache_seconds() -- the configured TTL,
        see DEFAULT_URL_CACHE_SECONDS. An explicit value always wins, so a caller
        that genuinely needs fresher data can ask for it.

        A cache hit means no request was made, so a caller recording "when did we
        check this" is attesting evaluation, not retrieval: the real bound on the
        data's age is the returned value's age plus nothing, and at worst the TTL.
        """
        content, status = self._url_request_with_status(url, cache, timeout, headers)
        self.last_url_status = status
        return content, status

    def _url_request_with_status(self, url, cache, timeout, headers):
        """url_request_with_status() without the last_url_status bookkeeping."""
        self.last_url_error = None
        if cache is None:
            cache = url_cache_seconds()

        # Check the cache first
        cache_sql = f"""SELECT content, timestamp FROM {KospexSchema.TBL_URL_CACHE} WHERE url = ?"""
        data = self.kospex_db.query(cache_sql, (url,))
        result = next(data, None)

        if result and (time.time() - result["timestamp"]) < cache:
            # Cache is valid
            return result["content"], 200

        # Fetch new content and update the cache. Counted before the request, not
        # after, so a failed fetch still counts as a round trip spent -- it cost
        # the same wall-clock time as a successful one.
        self.url_fetches += 1
        if self.on_fetch:
            self.on_fetch()
        try:
            response = requests.get(url, timeout=timeout, headers=headers)
            response.raise_for_status()  # Raise an exception for HTTP errors
            content = response.text

            # Insert or update the cache
            url_cache = {"url": url, "content": content, "timestamp": int(time.time())}
            self.kospex_db.table(KospexSchema.TBL_URL_CACHE).upsert(url_cache, pk=["url"])

            return content, 200

        except requests.HTTPError as e:
            status = e.response.status_code if e.response is not None else None
            return None, status
        except requests.RequestException as e:
            # No response at all. Logged, and kept on last_url_error, because
            # the (None, None) return alone reads as "nothing there".
            self.last_url_error = e
            count, first = self.url_failures.get(type(e).__name__, (0, e))
            self.url_failures[type(e).__name__] = (count + 1, first)
            log.warning("Request to %s failed: %s: %s", url, type(e).__name__, e)
            return None, None

    def url_request(self, url, cache=None, timeout=10, headers=None):
        """Make a request to a URL, and use the cached version is less than [cache] seconds

        cache=None delegates to url_request_with_status, so this inherits the
        configured TTL rather than pinning its own default.
        """
        content, _status = self.url_request_with_status(
            url, cache=cache, timeout=timeout, headers=headers
        )
        return content

    def get_repo_ids(self):
        """return a list of repo_ids"""

        sql = """SELECT DISTINCT(_repo_id)
        FROM commits c
        """
        data = self.kospex_db.query(sql, [])
        results = []
        for row in data:
            results.append(row["_repo_id"])

        return results

    def author_tech(self, author_email=None, repo_id=None):
        """Return the tech stack for an author"""

        results = []
        params = []

        kd = KospexData(self.kospex_db)
        kd.from_table("commit_files", "commits")

        kd.select_as("DISTINCT(author_email)", "author_email")
        kd.select("_ext")
        kd.select_as("count(*)", "commits")
        kd.select_latest_date("author_when", "last_commit")
        kd.select_earliest_date("author_when", "first_commit")
        # TODO - fix parsing of multiple SQL functions
        kd.select_raw("COUNT(DISTINCT(commits._repo_id)) as repos")

        kd.where_join("commits", "hash", "commit_files", "hash")
        kd.where_join("commits", "_repo_id", "commit_files", "_repo_id")
        # kd.where_join("commit_files", "file_path", "file_metadata", "Provider")
        # kd.where_join("commit_files", "_repo_id", "file_metadata", "_repo_id")
        # kd.where_join("commit_files", "hash", "file_metadata", "hash")

        kd.group_by("author_email", "_ext")
        kd.order_by("commits", "DESC")

        author_where = ""
        if author_email:
            params.append(author_email)
            author_where = "AND c.author_email = ?"
            kd.where("author_email", "=", author_email)

        repo_where = ""
        if repo_id:
            params.append(repo_id)
            repo_where = "AND c._repo_id = ?"
            kd.where("commits._repo_id", "=", repo_id)

        # We're going to need a few lookups
        # Potentially we could do this in a nasty join, but it's easier to read this way

        # we need the number of distinct authors per file as well as the number of commits per file
        sql = f"""SELECT DISTINCT(author_email) as author_email, _ext, count(*) 'commits',
        strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') 'last_commit', strftime('%Y-%m-%dT%H:%M:%SZ', MIN(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') 'first_commit',
        COUNT(DISTINCT(c._repo_id)) 'repos'
        FROM commit_files cf, commits c
        WHERE cf._repo_id = c._repo_id
        AND cf.hash = c.hash {author_where} {repo_where}
        GROUP BY author_email, _ext
        ORDER BY commits DESC
        """
        # print(sql)

        # data = self.kospex_db.query(sql, params)
        data = self.kospex_db.query(kd.generate_sql(), kd.params)
        for row in data:
            row["last_seen"] = KospexUtils.days_ago(row["last_commit"])
            row["first_seen"] = KospexUtils.days_ago(row["first_commit"])
            row["days_active"] = int(row.get("first_seen", 0)) - int(row.get("last_seen", 0))
            # row['years_active'] = round(row['days_active'] / 365,2)
            row["years_active"] = f"{row['days_active'] / 365:.3f}"
            results.append(row)

        return results

    def author_languages(self, author_email):
        """
        Return an author's technology by language, most commits first.

        Each historical path is named by panopticas, as file_metadata.Language
        is, so files since deleted or moved are still counted. A commit counts
        once under each language it touched.
        """
        sql = f"""SELECT c._repo_id AS _repo_id, c.hash AS hash,
        cf.file_path AS file_path,
        CAST(strftime('%s', c.author_when) AS INTEGER) AS authored
        FROM {KospexSchema.TBL_COMMIT_FILES} cf, {KospexSchema.TBL_COMMITS} c
        WHERE cf._repo_id = c._repo_id
        AND cf.hash = c.hash
        AND c.author_email = ?
        """

        names = {}  # path -> language: one file recurs across many commits
        grouped = defaultdict(
            lambda: {"commits": set(), "files": set(), "repos": set(),
                     "first": None, "last": None})

        for row in self.kospex_db.query(sql, [author_email]):
            repo_id, path, authored = row["_repo_id"], row["file_path"], row["authored"]
            if path not in names:
                names[path] = (Panopticas.get_language(path, skip_shebang=True)
                               if path else "Unknown")
            group = grouped[names[path]]
            group["commits"].add((repo_id, row["hash"]))
            group["files"].add((repo_id, path))
            group["repos"].add(repo_id)
            if authored is not None:
                if group["first"] is None or authored < group["first"]:
                    group["first"] = authored
                if group["last"] is None or authored > group["last"]:
                    group["last"] = authored

        def iso(epoch):
            if epoch is None:
                return None
            return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        results = []
        for language, group in grouped.items():
            first_commit, last_commit = iso(group["first"]), iso(group["last"])
            first_seen = KospexUtils.days_ago(first_commit)
            last_seen = KospexUtils.days_ago(last_commit)
            days_active = int(first_seen) - int(last_seen)
            results.append({
                "language": language,
                "commits": len(group["commits"]),
                "files": len(group["files"]),
                "repos": len(group["repos"]),
                "first_commit": first_commit,
                "last_commit": last_commit,
                "first_seen": first_seen,
                "last_seen": last_seen,
                "days_active": days_active,
                "years_active": f"{days_active / 365:.3f}",
            })

        results.sort(key=lambda row: (-row["commits"], row["language"]))
        return results

    # def summarise_dev_commits(self, commits):
    #     """
    #     Summarize commits by author_email and language.

    #     Args:
    #         commits: List of dicts with commit information

    #     Returns:
    #         List of dicts with summarized information
    #     """
    #     # Group by (author_email, language)
    #     grouped = defaultdict(lambda: {
    #         'commits': [],
    #         'repo_ids': set()
    #     })

    #     for commit in commits:
    #         key = (commit['author_email'], commit['language'])
    #         grouped[key]['commits'].append(commit['committer_when'])
    #         if '_repo_id' in commit:
    #             grouped[key]['repo_ids'].add(commit['_repo_id'])

    #     # Build summary list
    #     summary = []
    #     for (author_email, language), data in grouped.items():
    #         # Sort commits to get first and last
    #         commit_dates = sorted(data['commits'])

    #         summary.append({
    #             'author_email': author_email,
    #             'first_commit': commit_dates[0],
    #             'last_commit': commit_dates[-1],
    #             'language': language,
    #             'commits': len(commit_dates),
    #             'repos': len(data['repo_ids'])
    #         })

    #     # Sort by author_email, then language for consistent output
    #     summary.sort(key=lambda x: (x['author_email'], x['language']))

    #     return summary

    def summarise_dev_commits(self, commits):
        """
        Summarize commits by author_email and language.

        Args:
            commits: List of dicts with commit information

        Returns:
            List of dicts with summarized information
        """
        # Group by (author_email, language)
        grouped = defaultdict(lambda: {"commits": [], "repo_ids": set(), "file_paths": set()})

        for commit in commits:
            key = (commit["author_email"], commit["language"])
            grouped[key]["commits"].append(commit["committer_when"])
            if "_repo_id" in commit:
                grouped[key]["repo_ids"].add(commit["_repo_id"])
            if "file_path" in commit:
                grouped[key]["file_paths"].add(commit["file_path"])

        # Build summary list
        summary = []
        for (author_email, language), data in grouped.items():
            # Sort commits to get first and last
            commit_dates = sorted(data["commits"])

            years_active = 0

            last_seen = KospexUtils.days_ago(commit_dates[-1])
            first_seen = KospexUtils.days_ago(commit_dates[0])
            if last_seen is not None and first_seen is not None:
                days_active = first_seen - last_seen
            else:
                days_active = None

            if days_active:
                years_active = f"{days_active / 365:.3f}"

            first_commit = commit_dates[0]
            last_commit = commit_dates[-1]
            if "T" in first_commit:
                first_commit = first_commit.split("T")[0]
            if "T" in last_commit:
                last_commit = last_commit.split("T")[0]

            summary.append(
                {
                    "author_email": author_email,
                    "first_commit": first_commit,
                    "last_commit": last_commit,
                    "language": language,
                    "commits": len(commit_dates),
                    "repos": len(data["repo_ids"]),
                    "files": len(data["file_paths"]),
                    "years_active": years_active,
                }
            )

        # Sort by author_email, then language for consistent output
        summary.sort(key=lambda x: (x["author_email"], x["language"]))

        return summary

    @KospexUtils.timer(logger=log)
    def summarize_by_language(self, commits):
        """
        Summarize commits by language only (across all authors).

        Args:
            commits: List of dicts with commit information

        Returns:
            List of dicts with summarized information by language
        """
        # Group by language only
        grouped = defaultdict(lambda: {"commits": [], "repo_ids": set(), "file_paths": set()})

        for commit in commits:
            language = commit["language"]
            grouped[language]["commits"].append(commit["committer_when"])
            if "_repo_id" in commit:
                grouped[language]["repo_ids"].add(commit["_repo_id"])
            if "file_path" in commit:
                grouped[language]["file_paths"].add(commit["file_path"])

        # Build summary list
        summary = []
        for language, data in grouped.items():
            # Sort commits to get first and last
            commit_dates = sorted(data["commits"])
            years_active = 0

            last_seen = KospexUtils.days_ago(commit_dates[-1])
            first_seen = KospexUtils.days_ago(commit_dates[0])
            if last_seen is not None and first_seen is not None:
                days_active = first_seen - last_seen
            else:
                days_active = None

            if days_active:
                years_active = f"{days_active / 365:.3f}"

            first_commit = commit_dates[0]
            last_commit = commit_dates[-1]
            if "T" in first_commit:
                first_commit = first_commit.split("T")[0]
            if "T" in last_commit:
                last_commit = last_commit.split("T")[0]

            summary.append(
                {
                    "language": language,
                    "first_commit": first_commit,
                    "last_commit": last_commit,
                    "commits": len(commit_dates),
                    "repos": len(data["repo_ids"]),
                    "files": len(data["file_paths"]),
                    "years_active": years_active,
                }
            )

        # Sort by language for consistent output
        summary.sort(key=lambda x: x["language"])

        return summary

    def get_last_sync_datetime(self):
        """
        Return the last sync datetime of the most recent repo sync
        Used to determine if data should be updated
        """

        sql = f"""SELECT * FROM {KospexSchema.TBL_REPOS} ORDER BY last_sync DESC LIMIT 1"""
        data = self.kospex_db.query(sql, [])
        record = next(data, None)
        if record:
            return record["last_sync"]
        return None

    def get_file_authors(self, file_name=None, repo_id=None):
        """
        Return authors for a given file_name and repo_id
        """
        results = []
        kd = KospexData(self.kospex_db)
        kd.from_table("commit_files", "commits")

        kd.select_as("DISTINCT(author_email)", "author_email")
        kd.select("file_path")
        kd.select_as("count(*)", "commits")
        kd.select_latest_date("commit_files.committer_when", "committer_when")
        kd.where("commits._repo_id", "=", repo_id)
        kd.where("file_path", "=", file_name)

        kd.where_join("commits", "hash", "commit_files", "hash")

        kd.group_by("author_email", "file_path")
        # Ordering on the already-normalised UTC alias, not the raw column.
        kd.order_by("committer_when", "DESC")

        data = self.kospex_db.query(kd.generate_sql(), kd.params)
        for row in data:
            row["_repo_id"] = repo_id
            results.append(row)

        return results

    def developer_tech(self, author_email=None, repo_id=None, developers=None, year=None):
        """
        Return the tech stack for an author or repo
        This function is part of
        https://github.com/kospex/kospex/issues/63
        """

        results = []
        params = []

        kd = KospexData(self.kospex_db)
        kd.from_table("commit_files", "commits")

        # kd.select_raw("DISTINCT(LOWER(author_email)) as author_email")
        kd.select_raw("LOWER(author_email) as author_email")
        # kd.select_as("DISTINCT(author_email)", "author_email")
        kd.select("_ext", "file_path", "commits.committer_when", "commits._repo_id")
        # kd.select_as("count(*)", "commits")

        # We need to do the following on the language when we've extracted it
        # kd.select_as("MAX(author_when)", "last_commit")
        # kd.select_as("MIN(author_when)", "first_commit")

        # TODO - fix parsing of multiple SQL functions
        # kd.select_raw("COUNT(DISTINCT(commits._repo_id)) as repos")

        kd.where_join("commits", "hash", "commit_files", "hash")
        # kd.where_join("commits", "_repo_id", "commit_files", "_repo_id")
        # kd.where_join("commit_files", "file_path", "file_metadata", "Provider")
        # kd.where_join("commit_files", "_repo_id", "file_metadata", "_repo_id")
        # kd.where_join("commit_files", "hash", "file_metadata", "hash")

        # kd.group_by("author_email")
        # kd.group_by("author_email","_ext")
        # kd.order_by("commits", "DESC")

        if author_email:
            params.append(author_email)
            kd.where("author_email", "=", author_email)

        if repo_id:
            params.append(repo_id)
            kd.where("commits._repo_id", "=", repo_id)

        if year:
            start_date = datetime(year, 1, 1)
            start_iso = start_date.isoformat()  # "2023-01-01T00:00
            log.debug("developer_tech start date: %s", start_iso)
            end_date = datetime(year, 12, 31, 23, 59, 59)
            end_iso = end_date.isoformat()  # "2023-01-01T00:00
            log.debug("developer_tech end date: %s", end_iso)
            kd.where("commits.committer_when", ">=", start_iso)
            kd.where("commits.committer_when", "<=", end_iso)

        # We're going to need a few lookups
        # Potentially we could do this in a nasty join, but it's easier to read this way

        data = self.kospex_db.query(kd.generate_sql(), kd.params)
        for row in data:
            #     row['last_seen'] = KospexUtils.days_ago(row['last_commit'])
            #     row['first_seen'] = KospexUtils.days_ago(row['first_commit'])
            #     row['days_active'] = int(row.get('first_seen',0)) - int(row.get('last_seen',0))
            #     row['years_active'] = f"{row['days_active'] / 365:.3f}"
            row["language"] = Panopticas.get_language(row["file_path"], skip_shebang=True)
            results.append(row)

        # summarise the results
        # summary = self.summarise_dev_commits2(results)
        summary = []
        if developers or author_email:
            summary = self.summarise_dev_commits(results)
        else:
            summary = self.summarize_by_language(results)

        # return results
        return summary

    def tech_commits(self, author_email=None, repo_id=None):
        """ " Return a KospexData object with tables joined"""
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table("commits", "commit_files")
        kd.select("_ext")
        kd.select_as("COUNT(*)", "commits")
        # TODO - handle author_email and repo_id in the where clause
        if author_email:
            kd.where("author_email", "=", author_email)
        kd.where_join("commits", "_repo_id", "commit_files", "_repo_id")
        kd.where_join("commits", "hash", "commit_files", "hash")
        kd.group_by("_ext")
        kd.order_by("commits", "DESC")
        return kd

    def observations_summary(self, repo_id=None, observation_key=None):
        """Return a summary of # observations per repo"""
        sql = """SELECT _repo_id, count(*) as observations
        FROM observations
        GROUP BY _repo_id
        ORDER BY observations DESC
        """
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_OBSERVATIONS)
        kd.select("_repo_id")
        kd.select_as("COUNT(*)", "observations")
        kd.group_by("_repo_id")
        kd.order_by("observations", "DESC")

        if repo_id:
            kd.where("_repo_id", "=", repo_id)
            kd.select("observation_key")
            kd.group_by("observation_key")

        if observation_key:
            kd.where("observation_key", "=", observation_key)
            kd.select("file_path")
            kd.group_by("file_path")

        data = kd.execute()
        return data

        # return kd.execute()

    def get_repos(self, **kwargs):
        """
        Return a list of repos.
        Parameters:
            server: git server
            email: author email

        The parameters are "ands" and not "ors"
        which means that if both are provided, the query will return
        repos that match both criteria.
        """
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_REPOS)
        kd.select("*")

        request_id = kwargs.pop("request_id", None)
        kd.set_params_by_id(kwargs, request_id=request_id)

        if server := kwargs.get("server"):
            kd.where("_git_server", "=", server)

        repos = kd.execute()

        if email := kwargs.get("email"):
            # We have to do a query on the commits table
            # to get the repos for a given email
            kd_email = KospexData(kospex_db=self.kospex_db)
            kd_email.from_table(KospexSchema.TBL_COMMITS)
            kd_email.select_as("DISTINCT(_repo_id)", "_repo_id")
            kd_email.where("author_email", "=", email)
            author_repos = kd_email.execute()
            author_set = set([r["_repo_id"] for r in author_repos])
            author_results = []
            for repo in repos:
                if repo["_repo_id"] in author_set:
                    author_results.append(repo)
            repos = author_results

        for repo in repos:
            repo["years_active"] = "Unknown"
            # print(f"Repo ID: {repo['_repo_id']}, First Seen: {repo['first_seen']}, Last Seen: {repo['last_seen']}")
            if repo["first_seen"] and repo["last_seen"]:
                if "\n" in repo["first_seen"]:
                    # print("First seen date is invalid")
                    dates = repo["first_seen"].split("\n")
                    repo["first_seen"] = dates[0]

                if "\n" in repo["last_seen"]:
                    # print("Last seen date is invalid")
                    dates = repo["last_seen"].split("\n")
                    repo["last_seen"] = dates[0]

                days = KospexUtils.days_between_datetimes(repo["first_seen"], repo["last_seen"])
                # print(f"Repo ID: {repo['_repo_id']}, Days Active: {days}")

                repo["days_active"] = days
                if days > 0:
                    repo["years_active"] = f"{days / 365:.2f}"
                else:
                    repo["years_active"] = 0
                ##self.get_repo_last_sync(repo['_repo_id'])

        return repos

    def get_repos_last_sync(self, older_than=None, newer_than=None):
        """
        Get repos that were last synced before or after a given date.
        """
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_REPOS)
        kd.select("*")
        if older_than:
            kd.where("last_sync", "<", older_than)
        if newer_than:
            kd.where("last_sync", ">", newer_than)
        if older_than and newer_than:
            raise ValueError("Cannot specify both older_than and newer_than")

        return kd.execute()

    def get_observations(self, repo_id=None, observation_key=None):
        """Return a list of observations for a repo_id and observation_key"""
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_OBSERVATIONS)
        kd.select("*")
        if repo_id:
            kd.where("_repo_id", "=", repo_id)
        if observation_key:
            kd.where("observation_key", "=", observation_key)
        kd.where("latest", "=", 1)

        return kd.execute()

    def get_single_observation(
        self, repo_id=None, observation_key=None, hash=None, file_path=None, uuid=None
    ):
        """Return a single observation for a repo_id and observation_key"""
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_OBSERVATIONS)
        kd.select("*")
        if repo_id:
            kd.where("_repo_id", "=", repo_id)
        if observation_key:
            kd.where("observation_key", "=", observation_key)
        if hash:
            kd.where("hash", "=", hash)
        if file_path:
            kd.where("file_path", "=", file_path)
        if uuid:
            kd.where("uuid", "=", uuid)

        kd.order_by("created_at", "desc")
        kd.limit(1)

        return kd.execute()

    def add_observation(self, observation):
        """
        Add an observations to the database
        observation is a dict with a minimum of keys _repo_id, hash, file_path, observation_key
        The other fields are decribed in the Observation class
        which is based on kospex_schema.py table definition in TBL_OBSERVATIONS
        We'll need to set older observations to be latest = 0
        New observations should be latest = 1
        """

        # Reset "last" flags to false
        reset_last_sql = f"""UPDATE {KospexSchema.TBL_OBSERVATIONS} SET LATEST = 0
        WHERE _repo_id = ? AND hash = ? AND file_path = ? AND observation_key = ? and latest = 1"""
        self.kospex_db.execute(
            reset_last_sql,
            [
                observation["_repo_id"],
                observation["hash"],
                observation["file_path"],
                observation["observation_key"],
            ],
        )

        self.kospex_db.table(KospexSchema.TBL_OBSERVATIONS).insert(
            observation, pk=["_repo_id", "hash", "file_path", "observation_key", "latest"]
        )
        # self.kospex_db.table(KospexSchema.TBL_OBSERVATIONS).insert_all(observations)

    # TODO - this is copilot generated code, needs refactoring to a kdata object
    #    def get_observations_summary(self, repo_id=None, observation_key=None):
    #        """ Return a list of observations for a repo_id and observation_key """
    #        sql = f"""SELECT observation_key, count(*) as count FROM {KospexSchema.TBL_OBSERVATIONS} WHERE _repo_id = ? GROUP BY observation_key"""
    #        params = [repo_id]
    #        data = self.kospex_db.query(sql, params)
    #        results = []
    #        for row in data:
    #            results.append(row)
    #        return results

    def get_observations_summary(self, repo_id=None, observation_key=None):
        """Return a list of observations for a repo_id and observation_key"""
        sql = f"""SELECT observation_key, count(*) as count FROM {KospexSchema.TBL_OBSERVATIONS} WHERE _repo_id = ? GROUP BY observation_key"""
        params = [repo_id]
        data = self.kospex_db.query(sql, params)
        results = []
        for row in data:
            results.append(row)
        return results

    def git_servers(self):
        """Return a list of git servers"""
        sql = f"""SELECT DISTINCT(server) FROM {KospexSchema.TBL_REPOS}"""
        data = self.kospex_db.query(sql)
        results = []
        for row in data:
            results.append(row["server"])
        return results

    def commit_stats(self, days=None, repo_id=None):
        """Return per-author commit stats, with merges counted separately.

        ``commits`` counts authorship. ``merges`` counts clean merges — commits
        that combine work already credited to the branch commits, and so are not
        authorship by whoever merged (#170). Counting them as commits inflated
        maintainers and release managers, the exact population key_person()
        exists to find.

        Merges are reported rather than discarded because merging is evidence of
        knowledge in its own right: the merger read and accepted other people's
        changes into the subsystem. The count is only comparable *within* a repo
        — a project using squash-and-merge produces no merge commits at all, so
        zero means "this repo squashes", not "does not integrate".
        """
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.select_as("DISTINCT(author_email)", "author")
        kd.select_earliest_date("author_when", "first_commit")
        kd.select_latest_date("author_when", "last_commit")
        kd.select_raw(f"SUM(CASE WHEN {AUTHORSHIP_COMMIT} THEN 1 ELSE 0 END) AS commits")
        kd.select_raw(f"SUM(CASE WHEN {AUTHORSHIP_COMMIT} THEN 0 ELSE 1 END) AS merges")
        kd.group_by("author")
        kd.order_by("commits", "DESC")

        if repo_id:
            kd.where("_repo_id", "=", repo_id)

        if days:
            from_date = KospexUtils.days_ago_iso_date(days)
            kd.where("committer_when", ">", from_date)

        return kd.execute()

    def author_commit_aggregates(self, repo_ids, days=90, chunk_size=500):
        """Per-author commit counts for many repos, one grouped query per chunk.

        Returns {repo_id: [row, ...]}, each row with author, commits, merges,
        active_commits, first_commit and last_commit. The counts follow
        commit_stats(): ``commits`` is authorship (merges excluded, #170),
        ``active_commits`` is authorship within the last ``days`` by committer
        time, and first/last commit are author time as ISO-8601 UTC.

        Shared by `krunner key-person` and `krunner bus-factor`. repo_ids is
        chunked to stay under SQLite's 999-variable limit (the default before
        3.32; kospex supports 3.26).
        """
        since = KospexUtils.days_ago_iso_date(days)
        fmt = KospexData._UTC_ISO
        repo_ids = list(repo_ids)
        results = {repo_id: [] for repo_id in repo_ids}
        for start in range(0, len(repo_ids), chunk_size):
            chunk = repo_ids[start:start + chunk_size]
            placeholders = ", ".join("?" for _ in chunk)
            sql = f"""
                SELECT _repo_id, author_email,
                    SUM(CASE WHEN {AUTHORSHIP_COMMIT} THEN 1 ELSE 0 END) AS commits,
                    SUM(CASE WHEN {AUTHORSHIP_COMMIT} THEN 0 ELSE 1 END) AS merges,
                    SUM(CASE WHEN {AUTHORSHIP_COMMIT} AND committer_when > ?
                        THEN 1 ELSE 0 END) AS active_commits,
                    strftime('{fmt}', MIN(CAST(strftime('%s', author_when) AS INTEGER)),
                        'unixepoch') AS first_commit,
                    strftime('{fmt}', MAX(CAST(strftime('%s', author_when) AS INTEGER)),
                        'unixepoch') AS last_commit
                FROM {KospexSchema.TBL_COMMITS}
                WHERE _repo_id IN ({placeholders})
                GROUP BY _repo_id, author_email
            """
            for row in self.kospex_db.execute(sql, [since, *chunk]).fetchall():
                results[row[0]].append({
                    "author": row[1], "commits": row[2], "merges": row[3],
                    "active_commits": row[4], "first_commit": row[5],
                    "last_commit": row[6],
                })
        return results

    # Matches the partial index idx_commits_merge_authors (migration 0015)
    # exactly, so SQLite uses it. Not the same as NOT AUTHORSHIP_COMMIT for a
    # NULL parents: an unknown parent count is not treated as a merge.
    MERGE_COMMIT = "NOT (parents <= 1 OR _files > 0)"

    def repo_author_emails(self, repo_ids, window=None, days=90, chunk_size=500):
        """Per repo, everyone who authored code in it: {repo_id: {author_email: recent}}.

        Authorship only: an author whose every commit is a merge is left out,
        because a merge's author merged the code rather than wrote it (#170).
        All time, unless ``window`` limits it to the last ``window`` days.
        ``recent`` is True when that author authored a non-merge commit here in
        the last ``days``. A repo with no authors maps to {}. Author time.

        Two grouped queries: every commit, from idx_commits_repo_author_when,
        and merge commits, from the partial index idx_commits_merge_authors.
        Filtering merges in one query reads every commit row instead (about
        10s on a 1.4M-commit DB, against about 1s). repo_ids is chunked for
        SQLite's 999-variable limit (kospex supports 3.26).
        """
        repo_ids = list(repo_ids)
        results = {repo_id: {} for repo_id in repo_ids}
        for start in range(0, len(repo_ids), chunk_size):
            chunk = repo_ids[start:start + chunk_size]
            placeholders = ", ".join("?" for _ in chunk)
            params = [f"-{int(days)} day", *chunk]
            window_sql = ""
            if window is not None:
                window_sql = "AND date(author_when) > date('now', ?)"
                params.append(f"-{int(window)} day")
            counts = {}
            for merges_only in (False, True):
                merge_sql = f"AND {self.MERGE_COMMIT}" if merges_only else ""
                sql = f"""
                    SELECT _repo_id, author_email, COUNT(*),
                        SUM(date(author_when) > date('now', ?))
                    FROM {KospexSchema.TBL_COMMITS}
                    WHERE _repo_id IN ({placeholders}) {merge_sql} {window_sql}
                    GROUP BY _repo_id, author_email
                """
                for repo_id, email, n, recent in self.kospex_db.execute(sql, params).fetchall():
                    total = counts.setdefault((repo_id, email), [0, 0])
                    sign = -1 if merges_only else 1
                    total[0] += sign * n
                    total[1] += sign * (recent or 0)
            for (repo_id, email), (authored, recent) in counts.items():
                if authored > 0:
                    results[repo_id][email] = recent > 0
        return results

    def author_last_active(self, days, key=None):
        """When each author last committed, for anyone who did in the last ``days``.

        Returns {author_email: 'YYYY-MM-DD'}, or with ``key`` grouped:
        {key(_git_server, _git_owner): {author_email: 'YYYY-MM-DD'}}. Any commit
        counts, merges included: merging is still being here. One query serves
        several presence windows (`kospex orphans` Present and Active).
        """
        sql = f"""SELECT _git_server, _git_owner, author_email, MAX(date(author_when))
            FROM {KospexSchema.TBL_COMMITS}
            WHERE date(author_when) > date('now', ?)
            GROUP BY _git_server, _git_owner, author_email"""
        found = {}
        for server, owner, email, last in self.kospex_db.execute(
                sql, [f"-{int(days)} day"]).fetchall():
            target = found if key is None else found.setdefault(key(server, owner), {})
            if last > target.get(email, ""):
                target[email] = last
        return found

    def repos_table(self, server=None, repo_ids=None, id_params=None):
        """Rows from the repos table, by _repo_id.

        All of them; one server's; the listed repo_ids; or a web scope
        (id_params from KospexWeb.get_id_params: repo_id, org_key or server).
        Unlike repos(), which is built from commits, this includes a synced repo
        that has no commits, and carries last_sync / last_fetch.
        """
        if id_params:
            kd = KospexData(self.kospex_db)
            kd.from_table(KospexSchema.TBL_REPOS)
            kd.select("*")
            kd.set_params_by_id(id_params)
            kd.order_by("_repo_id", "ASC")
            return {row["_repo_id"]: row for row in kd.execute()}
        sql = f"SELECT * FROM {KospexSchema.TBL_REPOS}"
        if repo_ids is not None:
            repo_ids = list(repo_ids)
            found = {}
            for start in range(0, len(repo_ids), 500):
                chunk = repo_ids[start:start + 500]
                where = f" WHERE _repo_id IN ({', '.join('?' for _ in chunk)})"
                for row in self.kospex_db.query(sql + where, chunk):
                    found[row["_repo_id"]] = row
            return found
        params = []
        if server:
            sql += " WHERE _git_server = ?"
            params.append(server)
        return {row["_repo_id"]: row for row in self.kospex_db.query(sql + " ORDER BY _repo_id",
                                                                     params)}

    def key_person(self, days=None, repo_id=None, top=None):
        """
        Return a high level key person based on commits
        Top is the number of "top" authors to return
        Days is the number of preceding days to consider "active" for the key
        person. The default is 90 days.
        """

        active = self.commit_stats(repo_id=repo_id, days=days or 90)
        active_dict = {d["author"]: d for d in active}
        key = "commits"
        total_active_commits = sum(item[key] for item in active if key in item)

        authors = self.commit_stats(repo_id=repo_id)
        key = "commits"
        total_commits = sum(item[key] for item in authors if key in item)

        for a in authors:
            a["active_commits"] = active_dict.get(a["author"], {}).get("commits", 0)
            # A repo whose only commits are merges has no authorship commits.
            if total_commits > 0:
                a["% commits"] = f"{a['commits'] / total_commits * 100:.1f}%"
            else:
                a["% commits"] = "0%"

            # TODO - We only want to do this if we're printing the table, modify if we're dumping to CSV
            a["last_commit"] = KospexUtils.extract_db_date(a["last_commit"])
            a["first_commit"] = KospexUtils.extract_db_date(a["first_commit"])

            if total_active_commits > 0:
                a["% active"] = f"{a['active_commits'] / total_active_commits * 100:.1f}%"
            else:
                a["% active"] = "0%"

            days = KospexUtils.days_between_datetimes(
                a["first_commit"], a["last_commit"], min_one=True
            )
            tenure = f"{days / 365:.3f}"

            a["tenure"] = tenure

        authors_dict = {d["author"]: d for d in authors}

        if top is None:
            # If we haven't set a top X
            # Then we'll return all authors and their active commits
            return authors

        else:
            top_list = authors[:top]
            top_authors_dict = {d["author"]: d for d in authors[:top]}

            for a in active[:top]:
                a_dict = top_authors_dict.get(a["author"])
                if not a_dict:
                    a_dict = authors_dict[a["author"]]
                    top_list.append(a_dict)

            return top_list

    def update_developer_stats(self, repo_id):
        """
        Populate or refresh the developer_stats table for a given repo.
        Aggregates commit data from the commits table to compute per-developer
        stats for key person analysis. Sets stat_type to ALL_TIME.
        """
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        days_90_ago = KospexUtils.days_ago_iso_date(90)

        # Get repo metadata for the git_server/owner/repo fields
        repo = self.get_repo_by_id(repo_id)
        git_server = repo.get("_git_server", "") if repo else ""
        git_owner = repo.get("_git_owner", "") if repo else ""
        git_repo = repo.get("_git_repo", "") if repo else ""

        # Single query to get all developer stats including conditional 90-day count.
        # first_commit / last_commit are committer time, as everywhere on the web;
        # author time (kept by rebases and cherry-picks) goes in *_authored.
        sql = f"""
            SELECT
                author_email,
                COUNT(*) as total_commits,
                strftime('%Y-%m-%dT%H:%M:%SZ', MIN(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') as first_commit,
                strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') as last_commit,
                SUM(CASE WHEN committer_when > ? THEN 1 ELSE 0 END) as commits_last_90_days,
                strftime('%Y-%m-%dT%H:%M:%SZ', MIN(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') as first_authored,
                strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', author_when) AS INTEGER)), 'unixepoch') as last_authored
            FROM {KospexSchema.TBL_COMMITS}
            WHERE _repo_id = ?
            GROUP BY author_email
        """
        rows = list(self.kospex_db.execute(sql, [days_90_ago, repo_id]).fetchall())

        # Calculate repo totals for the per-developer percentages
        total_all_time = sum(row[1] for row in rows)
        total_90_days = sum(row[4] for row in rows)

        # One transaction per repo. sqlite-utils' execute() commits each write
        # on its own when no transaction is open, which cost a commit (and a
        # disk sync) per developer and let a failure leave the repo half-built.
        with self.kospex_db.atomic():
            # Delete existing ALL_TIME stats for this repo and insert fresh
            self.kospex_db.execute(
                f"DELETE FROM {KospexSchema.TBL_DEVELOPER_STATS} WHERE _repo_id = ? AND (stat_type = 'ALL_TIME' OR stat_type IS NULL)",
                [repo_id]
            )

            self.kospex_db.conn.executemany(
                f"""INSERT INTO {KospexSchema.TBL_DEVELOPER_STATS}
                    (author_email, total_commits, first_commit, last_commit,
                     commits_last_90_days, first_authored, last_authored,
                     last_update, stat_type,
                     _git_server, _git_owner, _git_repo, _repo_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ALL_TIME', ?, ?, ?, ?)""",
                [[row[0], row[1], row[2], row[3], row[4], row[5], row[6], now,
                  git_server, git_owner, git_repo, repo_id] for row in rows]
            )

            if total_all_time > 0:
                pct_sql = f"""
                    UPDATE {KospexSchema.TBL_DEVELOPER_STATS}
                    SET pct_all_time = ROUND(100.0 * total_commits / ?, 2),
                        pct_90_days = CASE WHEN ? > 0
                            THEN ROUND(100.0 * commits_last_90_days / ?, 2)
                            ELSE 0 END
                    WHERE _repo_id = ? AND stat_type = 'ALL_TIME'
                """
                self.kospex_db.execute(pct_sql, [total_all_time, total_90_days, total_90_days, repo_id])

        return len(rows)

    def update_developer_file_stats(self, repo_id):
        """
        Update the developer_stats rows for a repo with file-level stats
        (additions, deletions, unique_files) by joining commits to commit_files.
        Must be called after update_developer_stats which creates the rows.
        """
        days_90_ago = KospexUtils.days_ago_iso_date(90)

        sql = f"""
            SELECT
                c.author_email,
                SUM(cf.additions) as additions,
                SUM(cf.deletions) as deletions,
                COUNT(DISTINCT cf.file_path) as unique_files,
                SUM(CASE WHEN c.committer_when > ? THEN cf.additions ELSE 0 END) as additions_90_days,
                SUM(CASE WHEN c.committer_when > ? THEN cf.deletions ELSE 0 END) as deletions_90_days,
                COUNT(DISTINCT CASE WHEN c.committer_when > ? THEN cf.file_path END) as unique_files_90_days
            FROM {KospexSchema.TBL_COMMITS} c
            JOIN {KospexSchema.TBL_COMMIT_FILES} cf
                ON c.hash = cf.hash AND c._repo_id = cf._repo_id
            WHERE c._repo_id = ?
            GROUP BY c.author_email
        """
        rows = list(self.kospex_db.execute(
            sql, [days_90_ago, days_90_ago, days_90_ago, repo_id]
        ).fetchall())

        update_sql = f"""
            UPDATE {KospexSchema.TBL_DEVELOPER_STATS}
            SET additions = ?, deletions = ?, unique_files = ?,
                additions_90_days = ?, deletions_90_days = ?, unique_files_90_days = ?
            WHERE _repo_id = ? AND author_email = ?
        """
        # One transaction, as in update_developer_stats(). This used to end with
        # conn.commit(), which also committed any transaction a caller had open,
        # so the function couldn't run inside one (the rebuild task needs to).
        # Nested in a caller's atomic() this is a savepoint.
        with self.kospex_db.atomic():
            for row in rows:
                self.kospex_db.execute(
                    update_sql,
                    [row[1], row[2], row[3], row[4], row[5], row[6], repo_id, row[0]]
                )

        return len(rows)

    def refresh_developer_stats(self, repo_id):
        """Rebuild a repo's developer_stats rows, every column, in one transaction.

        The single entry point for sync (Kospex.sync_repo) and
        `kospex rebuild developer-stats`. update_developer_stats() deletes and
        re-inserts the rows without the file-level columns, which only
        update_developer_file_stats() writes. The rebuild used to repeat these
        steps itself and lost the second one (#352).

        One transaction: the rows are never committed without their file-level
        columns, and if either step fails the repo keeps its previous rows.
        Returns the number of developers written.
        """
        from kospex.db.transaction import write_transaction
        with write_transaction(self.kospex_db):
            developers = self.update_developer_stats(repo_id)
            self.update_developer_file_stats(repo_id)
        return developers

    def developer_stats_totals(self, repo_id):
        """A repo's developer and commit totals, for logging a refresh.

        ``authored`` and ``merges`` are counted as commit_stats() /
        `kospex key-person` count them, by the same AUTHORSHIP_COMMIT test:
        authored excludes merges, and the two add up to the repo's total
        commits. Named ``authored`` rather than ``commits`` so a log line
        cannot be read as the total. (developer_stats.total_commits still includes merges; see
        #354.) ``developers`` is the number of developer_stats rows.

        Deliberately no distinct-files count: commit_files has no index led by
        _repo_id, and COUNT(DISTINCT file_path) took ~20s on a 267k-commit repo.
        """
        developers = self.kospex_db.execute(
            f"SELECT COUNT(*) FROM {KospexSchema.TBL_DEVELOPER_STATS} "
            "WHERE _repo_id = ? AND stat_type = 'ALL_TIME'", [repo_id]).fetchone()[0]
        authored, merges = self.kospex_db.execute(
            f"SELECT COALESCE(SUM(CASE WHEN {AUTHORSHIP_COMMIT} THEN 1 ELSE 0 END), 0), "
            f"COALESCE(SUM(CASE WHEN {AUTHORSHIP_COMMIT} THEN 0 ELSE 1 END), 0) "
            f"FROM {KospexSchema.TBL_COMMITS} WHERE _repo_id = ?", [repo_id]).fetchone()
        return {"developers": developers, "authored": authored, "merges": merges}

    def has_developer_stats(self, repo_id):
        """Check if developer_stats exist for a given repo."""
        sql = f"SELECT COUNT(*) FROM {KospexSchema.TBL_DEVELOPER_STATS} WHERE _repo_id = ?"
        result = self.kospex_db.execute(sql, [repo_id]).fetchone()
        return result[0] > 0 if result else False

    def get_developer_stats(self, repo_id=None):
        """Return developer stats rows, optionally filtered by repo_id."""
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_DEVELOPER_STATS)
        kd.select("*")
        kd.order_by("total_commits", "DESC")
        if repo_id:
            kd.where("_repo_id", "=", repo_id)
        return kd.execute()

    def _stats_scope(self, org_key=None, repo_id=None, server=None):
        """WHERE clause and params scoping developer_stats like developers()."""
        clauses, params = [], []
        if repo_id:
            clauses.append("_repo_id = ?")
            params.append(repo_id)
        if org_key:
            git_server, org = _org_key_parts(org_key)
            clauses.append("_git_server = ? AND _git_owner = ?")
            params += [git_server, org]
        if server:
            clauses.append("_git_server = ?")
            params.append(server)
        return " AND ".join(clauses) or "1 = 1", params

    def _repos_without_stats(self):
        """repo_ids that have commits but no ALL_TIME developer_stats rows."""
        # Repos with commits, by a loose index scan of the primary key: one seek
        # per repo (8ms for 374 repos) instead of reading every commit (85ms+).
        with_commits = {r[0] for r in self.kospex_db.execute(f"""
            WITH RECURSIVE r(id) AS (
                SELECT MIN(_repo_id) FROM {KospexSchema.TBL_COMMITS}
                UNION ALL
                SELECT (SELECT MIN(_repo_id) FROM {KospexSchema.TBL_COMMITS} WHERE _repo_id > r.id)
                FROM r WHERE r.id IS NOT NULL
            ) SELECT id FROM r WHERE id IS NOT NULL""")}
        with_stats = {r[0] for r in self.kospex_db.execute(
            f"SELECT DISTINCT _repo_id FROM {KospexSchema.TBL_DEVELOPER_STATS} "
            "WHERE stat_type = 'ALL_TIME'")}
        return with_commits - with_stats

    # Rows written before last_commit moved to committer time
    _NOT_REBUILT = "stat_type IS NULL OR (stat_type = 'ALL_TIME' AND last_authored IS NULL)"

    # Gap repos are named in the SQL, twice: SQLite 3.26 allows 999 parameters.
    # With more gaps than this, the developer queries read commits for everything.
    _MAX_GAP_REPOS = 400

    def _stats_gap_repos(self):
        """repo_ids whose developer_stats are missing or out of date."""
        not_rebuilt = {r[0] for r in self.kospex_db.execute(
            f"SELECT DISTINCT _repo_id FROM {KospexSchema.TBL_DEVELOPER_STATS} "
            f"WHERE {self._NOT_REBUILT}")}
        return sorted(not_rebuilt | self._repos_without_stats())

    def developer_stats_coverage(self):
        """Repos whose developer_stats the summary pages would read wrongly.

        repos_not_rebuilt: rows written before last_commit moved to committer
        time (last_authored IS NULL, or a legacy NULL stat_type).
        repos_without_stats: repos with commits but no rows at all.
        The summary pages read developer_stats without a fallback, so while
        either is non-zero their counts are off for those repos.
        `kospex rebuild developer-stats` fixes both.
        """
        (not_rebuilt,) = self.kospex_db.execute(
            f"SELECT COUNT(DISTINCT _repo_id) FROM {KospexSchema.TBL_DEVELOPER_STATS} "
            f"WHERE {self._NOT_REBUILT}"
        ).fetchone()
        return {"repos_not_rebuilt": not_rebuilt,
                "repos_without_stats": len(self._repos_without_stats())}

    def developer_statuses(self, org_key=None, repo_id=None, server=None):
        """Each developer's last commit and status, from developer_stats.

        The same developers and statuses as developers() for the same scope,
        without scanning commits, provided every repo's stats were built since
        last_commit moved to committer time (see developer_stats_coverage()).
        """
        where, params = self._stats_scope(org_key=org_key, repo_id=repo_id, server=server)
        # last_commit is always UTC 'Z' text, so MAX over strings is MAX over time
        rows = self.kospex_db.query(
            f"""SELECT LOWER(author_email) AS author, MAX(last_commit) AS last_commit
            FROM {KospexSchema.TBL_DEVELOPER_STATS}
            WHERE stat_type = 'ALL_TIME' AND {where}
            GROUP BY LOWER(author_email)""",
            params,
        )
        data = []
        for row in rows:
            row["status"] = KospexUtils.development_status(row["last_commit"])
            data.append(row)
        return data

    def repo_statuses(self, org_key=None, repo_id=None, server=None):
        """Each repo's last commit and status, from developer_stats.

        The same repos and statuses as repos() for the same scope, under the
        same condition as developer_statuses().
        """
        where, params = self._stats_scope(org_key=org_key, repo_id=repo_id, server=server)
        rows = self.kospex_db.query(
            f"""SELECT _repo_id, MAX(last_commit) AS last_commit
            FROM {KospexSchema.TBL_DEVELOPER_STATS}
            WHERE stat_type = 'ALL_TIME' AND {where}
            GROUP BY _repo_id
            ORDER BY _repo_id""",
            params,
        )
        data = []
        for row in rows:
            row["days_ago"] = KospexUtils.days_ago(row["last_commit"])
            row["status"] = KospexUtils.development_status(row["last_commit"])
            data.append(row)
        return data

    # --- /developers/ ------------------------------------------------------
    # One developer is one lower-cased email. The per-(repo, email) source is
    # developer_stats, or commits where the stats can't answer.

    _DEVELOPER_COLUMNS = ("author_email", "committer_email")
    _DEVELOPER_SORTS = {
        # "last_seen asc" is the fewest days ago, so the latest commit first
        "last_seen": ("last_commit", {"asc": "DESC", "desc": "ASC"}),
        "commits": ("commits", {"asc": "ASC", "desc": "DESC"}),
        "repos": ("repos", {"asc": "ASC", "desc": "DESC"}),
        "email": ("email", {"asc": "ASC", "desc": "DESC"}),
    }

    @staticmethod
    def _window_filter(days, now):
        """WHERE clause and params for commits in the last 'days', or ("", [])."""
        if not days:
            return "", []
        # Clamped so the cutoff stays a real date (about 270 years)
        cutoff = now - timedelta(days=min(int(days), 100_000))
        # Times are compared as times. The text test, two days wider than any
        # UTC offset, only narrows what the index has to read.
        return (" AND committer_when > ? AND julianday(committer_when) > julianday(?)",
                [(cutoff - timedelta(days=2)).date().isoformat(), cutoff.isoformat()])

    def _developer_source(self, scope, use_stats, column, days, now):
        """SQL and params for one row per (repo, email).

        With use_stats, all-time authors come from developer_stats, and from
        commits only for the repos whose stats are missing or out of date.
        """
        if column not in self._DEVELOPER_COLUMNS:
            raise ValueError(f"not an email column: {column}")
        where, params = self._stats_scope(**scope)

        def from_commits(extra="", extra_params=()):
            return (f"""SELECT COALESCE({column}, '') AS email, _repo_id AS repo,
                _git_server, _git_owner, _git_repo, COUNT(*) AS commits,
                strftime('%Y-%m-%dT%H:%M:%SZ', MIN(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') AS first_commit,
                strftime('%Y-%m-%dT%H:%M:%SZ', MAX(CAST(strftime('%s', committer_when) AS INTEGER)), 'unixepoch') AS last_commit
                FROM {KospexSchema.TBL_COMMITS}
                WHERE {where}{extra}
                GROUP BY _repo_id, {column}""", params + list(extra_params))

        if not (use_stats and not days and column == "author_email"):
            return from_commits(*self._window_filter(days, now))

        gaps = self._stats_gap_repos()
        if len(gaps) > self._MAX_GAP_REPOS:
            return from_commits()

        marks = ", ".join("?" * len(gaps))
        skip = f" AND _repo_id NOT IN ({marks})" if gaps else ""
        stats = f"""SELECT COALESCE(author_email, '') AS email, _repo_id AS repo,
            _git_server, _git_owner, _git_repo, total_commits AS commits,
            first_commit, last_commit
            FROM {KospexSchema.TBL_DEVELOPER_STATS}
            WHERE stat_type = 'ALL_TIME' AND {where}{skip}"""
        if not gaps:
            return stats, params

        rest, rest_params = from_commits(f" AND _repo_id IN ({marks})", gaps)
        return f"{stats} UNION ALL {rest}", params + gaps + rest_params

    @staticmethod
    def _status_case(column):
        """The development_status() bands for a days-ago column."""
        return f"""CASE
            WHEN {column} IS NULL THEN 'unknown'
            WHEN {column} <= {int(KospexUtils.DEV_STATUS_ACTIVE_DAYS)} THEN 'active'
            WHEN {column} <= {int(KospexUtils.DEV_STATUS_AGING_DAYS)} THEN 'aging'
            WHEN {column} <= {int(KospexUtils.DEV_STATUS_STALE_DAYS)} THEN 'stale'
            ELSE 'unmaintained' END"""

    def _developer_people(self, scope, use_stats, column, days, now):
        """A WITH clause defining "people": one row per developer."""
        source, params = self._developer_source(scope, use_stats, column, days, now)
        sql = f"""WITH source AS ({source}),
            grouped AS (
                SELECT LOWER(email) AS email, SUM(commits) AS commits,
                COUNT(DISTINCT repo) AS repos, MIN(first_commit) AS first_commit,
                MAX(last_commit) AS last_commit
                FROM source GROUP BY LOWER(email)
            ),
            aged AS (
                SELECT *, ROUND(julianday(?) - julianday(last_commit), 2) AS last_seen
                FROM grouped
            ),
            people AS (SELECT *, {self._status_case("last_seen")} AS status FROM aged)
            """
        return sql, params + [now.isoformat()]

    def developer_status_counts(self, scope, use_stats=True, now=None, repo_status=None):
        """{"active", "aging", "stale", "unmaintained", "all"} developer counts.

        With repo_status, only the developers of the repos in that status are
        counted. A developer's own status is still from their latest commit
        anywhere in scope, not just in those repos.
        """
        now = now or datetime.now(timezone.utc)
        people, params = self._developer_people(scope, use_stats, "author_email", None, now)
        where = ""
        if repo_status:
            where = f"""WHERE email IN (
                SELECT LOWER(email) FROM source WHERE repo IN (
                    SELECT repo FROM (
                        SELECT repo, ROUND(julianday(?) - julianday(MAX(last_commit)), 2) AS seen
                        FROM source GROUP BY repo)
                    WHERE {self._status_case("seen")} = ?))"""
            params = params + [now.isoformat(), repo_status]
        found = dict(self.kospex_db.execute(
            f"{people} SELECT status, COUNT(*) FROM people {where} GROUP BY status", params
        ).fetchall())
        counts = {band: found.get(band, 0)
                  for band in ("active", "aging", "stale", "unmaintained")}
        counts["all"] = sum(found.values())
        return counts

    def developer_list(self, scope, use_stats=True, column="author_email", days=None,
                       status=None, search=None, sort="last_seen", direction="asc",
                       limit=None, offset=0, now=None):
        """(rows, total) of developers, filtered, sorted and optionally paged.

        column is author_email or committer_email, and rows are keyed by it.
        search is a case-insensitive "contains", with an exact match first.
        total counts the matching rows before limit and offset.
        """
        if sort not in self._DEVELOPER_SORTS:
            raise ValueError(f"unknown sort: {sort}")
        order_column, directions = self._DEVELOPER_SORTS[sort]
        if direction not in directions:
            raise ValueError(f"unknown sort direction: {direction}")

        now = now or datetime.now(timezone.utc)
        people, params = self._developer_people(scope, use_stats, column, days, now)

        clauses, filter_params = [], []
        if status:
            clauses.append("status = ?")
            filter_params.append(status)
        order, order_params = [], []
        if search:
            term = search.lower()
            escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("email LIKE ? ESCAPE '\\'")
            filter_params.append(f"%{escaped}%")
            order.append("(email = ?) DESC")
            order_params.append(term)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order += [f"{order_column} {directions[direction]}", "email ASC"]

        total = self.kospex_db.execute(
            f"{people} SELECT COUNT(*) FROM people {where}", params + filter_params
        ).fetchone()[0]
        if limit == 0:
            return [], total

        sql = f"""{people}
            SELECT email, commits, repos, first_commit, last_commit, last_seen, status
            FROM people {where} ORDER BY {", ".join(order)}"""
        page_params = []
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            page_params = [limit, offset]

        rows = []
        for row in self.kospex_db.query(
                sql, params + filter_params + order_params + page_params):
            rows.append({column: row.pop("email"), **row})
        return rows, total

    def busiest_scopes(self, scope, by="org", use_stats=True, limit=10, now=None):
        """The orgs or repos in scope with the most active developers.

        Rows are {"id": org_key or repo_id, "name", "active"}. One with nobody
        active is left out.
        """
        keys = {
            "org": ("_git_server || '~' || REPLACE(_git_owner, '/', '~~')", "_git_owner"),
            "repo": ("repo", "_git_repo"),
        }
        if by not in keys:
            raise ValueError(f"busiest by org or repo, not {by}")
        key, name = keys[by]
        now = now or datetime.now(timezone.utc)
        source, params = self._developer_source(scope, use_stats, "author_email", None, now)
        sql = f"""WITH source AS ({source}),
            people AS (
                SELECT {key} AS id, MAX({name}) AS name,
                ROUND(julianday(?) - julianday(MAX(last_commit)), 2) AS last_seen
                FROM source GROUP BY {key}, LOWER(email)
            )
            SELECT id, MAX(name) AS name, COUNT(*) AS active FROM people
            WHERE last_seen <= {int(KospexUtils.DEV_STATUS_ACTIVE_DAYS)}
            GROUP BY id ORDER BY active DESC, id ASC LIMIT ?"""
        return list(self.kospex_db.query(sql, params + [now.isoformat(), limit]))

    def committer_count(self, scope, days=None, now=None):
        """Distinct committers (lower-cased email) in scope, optionally windowed."""
        where, params = self._stats_scope(**scope)
        window, window_params = self._window_filter(days, now or datetime.now(timezone.utc))
        return self.kospex_db.execute(
            f"""SELECT COUNT(DISTINCT LOWER(committer_email))
            FROM {KospexSchema.TBL_COMMITS} WHERE {where}{window}""",
            params + window_params,
        ).fetchone()[0]

    def groups(self, params=None):
        """Return a list of groups"""
        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_GROUPS)

        if not params:
            kd.select_as("DISTINCT(group_name)", "name")
        elif params.get("delete"):
            kd.delete()
            kd.where("group_name", "=", params.get("name"))
        elif params.get("show"):
            kd.select("*")
            kd.where("group_name", "=", params.get("name"))
        else:
            exit("Not implemented")

        return kd.execute()

    def get_repo_by_id(self, repo_id):
        """Return a repo by id"""
        sql = f"""SELECT * FROM {KospexSchema.TBL_REPOS} WHERE _repo_id = ?"""
        data = self.kospex_db.query(sql, [repo_id])
        return next(data, None)

    def get_repo_id_lookup(self):
        """
        Return a repo_id lookup
        """
        sql = f"""SELECT * FROM {KospexSchema.TBL_REPOS}"""
        data = self.kospex_db.query(sql)
        results = {}
        for row in data:
            # print(row)
            results[row["_repo_id"]] = row
        return results

    def get_repo_file_paths(self, repo_id=None):
        """Return a ``{_repo_id: file_path}`` lookup for repos with a
        local clone path set.

        Args:
            repo_id: Optional ``server~org~repo`` filter. ``None``
                returns all repos.

        Returns:
            dict: ``{_repo_id: file_path}``. Empty when no matching repo
            has a ``file_path``.
        """
        return {
            r["_repo_id"]: r["file_path"]
            for r in self.get_repos(request_id=repo_id)
            if r.get("file_path")
        }

    # TODO - refactor to one repos query using KospexData
    # def repos(self,  **kwargs):
    #    """ Return a list of repos """
    #    kd = KospexData(kospex_db=self.kospex_db)
    #    kd.from_table(KospexSchema.TBL_REPOS)
    #    kd.select("*")
    #    return kd.execute()

    def get_graph_info(
        self, org_key=None, author_email=None, repo_id=None, git_server=None, by_repo=None,
        ignore_case=False,
    ):
        """
        Return a list of repos and developers for graphing
        If by_repo is True, group by repo and NOT the author
        If ignore_case is True, author_email matches regardless of case. Graph
        node ids are lowercased, so a lookup from a node needs it.
        """
        params = locals()

        org = None
        server = None

        if org_key:
            server, org = _org_key_parts(org_key)

        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        if by_repo:
            kd.select("_repo_id")
            kd.select_as("LOWER(author_email)", "author")
        else:
            # kd.select_as("DISTINCT(author_email)", "author")
            kd.select_raw("DISTINCT(LOWER(author_email)) as author")
            kd.select("_repo_id")

        kd.select_as("COUNT(*)", "commits")
        kd.select_latest_date("committer_when", "last_commit")
        # kd.select_as("_git_repo", "repo")
        kd.select("_git_repo")

        if org_key:
            kd.where("_git_owner", "=", org)
            kd.where("_git_server", "=", server)

        if git_server:
            kd.where("_git_server", "=", git_server)

        if author_email and ignore_case:
            kd.where_clause.append("LOWER(author_email) = ?")
            kd.params.append(author_email.lower())
        elif author_email:
            kd.where("author_email", "=", author_email)

        if repo_id:
            kd.where("_repo_id", "=", repo_id)

        if by_repo:
            kd.group_by("_repo_id")
        else:
            kd.group_by("author", "_repo_id")

        return kd.execute()

    def get_repo_files_graph_info(self, repo_id):
        """
        Return a list of repos and developers for graphing
        """

        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_COMMITS)
        kd.from_table(KospexSchema.TBL_COMMIT_FILES)
        kd.select_as("DISTINCT(author_email)", "author")
        kd.select("file_path")
        kd.select_as("COUNT(*)", "commits")
        kd.where("commits._repo_id", "=", repo_id)
        kd.where_join(
            KospexSchema.TBL_COMMITS, "_repo_id", KospexSchema.TBL_COMMIT_FILES, "_repo_id"
        )
        kd.where_join(KospexSchema.TBL_COMMITS, "hash", KospexSchema.TBL_COMMIT_FILES, "hash")
        kd.group_by("author", "file_path")

        return kd.execute()

    def get_metadata_files(self, filename=None, tag=None, repo_id=None):
        """
        Return a list of active metadata files by filename
        and not the full path
        """

        kd = KospexData(kospex_db=self.kospex_db)
        kd.from_table(KospexSchema.TBL_FILE_METADATA)
        kd.select("*")
        kd.where("latest", "=", 1)

        if filename:
            kd.where("Filename", "=", filename)

        if tag:
            kd.where_tag(tag)

        log.debug("get_metadata_files SQL: %s params: %s", kd.generate_sql(), kd.params)

        return kd.execute()

    # Commenting out, looks like this was a half attempt to refactor some of the graph API
    # def create_nodes(self, raw_data):
    #     """
    #     Process the details from get_graph_info
    #     return a data structure of
    #     data = {
    #         "nodes": [],
    #         "links": []
    #     }
    #     suitable for forced directed and bubble graphs
    #     """

    #     dev_lookup = {}
    #     repo_lookup = {}
    #     file_lookup = {}
    #     links = []
    #     nodes = []

    #     for element in raw_data:

    #         last_commit = element.get("last_commit")
    #         status = KospexUtils.development_status(KospexUtils.days_ago(last_commit))

    #         group_numbers = {}
    #         group_numbers['Active'] = 1
    #         group_numbers['Aging'] = 2
    #         group_numbers['Stale'] = 3
    #         group_numbers['Unmaintained'] = 4

    #         group = 1
    #         if org_key:
    #             # we only have 1 group, and that's developers
    #             group = 1
    #             # in graph, group is used to link between
    #         else:
    #             group = group_numbers.get(status,4)

    #         b64_email = KospexUtils.encode_base64(element.get('author'))

    #         #b64_bytes = base64.b64encode(element['author'].encode("utf-8"))
    #         #b64_email = b64_bytes.decode('utf-8')

    #         print(b64_email)

    #         if element['author'] not in dev_lookup:
    #             dev_lookup[element['author']] = { "id": element['author'],
    #                                              "id_b64": b64_email,
    #                                              "group": group,
    #                                              "label": KospexUtils.extract_github_username(element['author']),
    #                                              "info": element['author'],
    #                                              "commits": element.get("commits"),
    #                                              "status_group": group_numbers.get(status,4),
    #                                              "status": status,
    #                                              "last_commit": last_commit,
    #                                              "repos": 1 }
    #         else:
    #             dev_lookup[element['author']]['repos'] += 1

    #         if repo_id and not focus:
    #             # We're handling files not repos
    #             file_path = element.get('file_path')
    #             if element.get('file_path') not in file_lookup:
    #                 file_lookup[element['file_path']] = { "id": element['file_path'],
    #                                                 "group": 2,
    #                                                 "label": basename(element['file_path']),
    #                                                 "info": element['file_path'] }

    #         elif element['_repo_id'] not in repo_lookup:
    #             repo_lookup[element['_repo_id']] = { "id": element['_repo_id'],
    #                                                 "group": 2,
    #                                                 "commits": element.get("commits",0),
    #                                                 "status_group": group_numbers.get(status,4),
    #                                                 "status": status,
    #                                                 "last_commit": last_commit,
    #                                                 "label": element['_git_repo'],
    #                                                 "info": element['_repo_id'] }

    #         link_key = "_repo_id"

    #         if repo_id:
    #             link_key = "file_path"

    #         links.append({"source": element['author'],
    #                       "target": element.get(link_key),
    #                       "commits": element['commits']})

    #     for element in dev_lookup:
    #         nodes.append(dev_lookup[element])

    #     for element in repo_lookup:
    #         nodes.append(repo_lookup[element])

    #     for element in file_lookup:
    #         nodes.append(file_lookup[element])

    #     data = {
    #             "nodes": [
    #                 { "id": "Dev1", "group": 1, "info": "Developer 1 info" },
    #                 { "id": "Dev2", "group": 1, "info": "Developer 2 info" },
    #                 { "id": "Repo1", "group": 2, "info": "Repository 1 info" },
    #                 { "id": "Repo2", "group": 2, "info": "Repository 2 info" },
    #                 { "id": "Repo3", "group": 2, "info": "Repository 3 info" }
    #             ],
    #             "links": [
    #                 { "source": "Dev1", "target": "Repo1", "commits": 50 },
    #                 { "source": "Dev1", "target": "Repo2", "commits": 30 },
    #                 { "source": "Dev2", "target": "Repo1", "commits": 20 },
    #                 { "source": "Dev2", "target": "Repo3", "commits": 40 },
    #                 { "source": "Dev3", "target": "Repo2", "commits": 60 },
    #                 { "source": "Dev3", "target": "Repo3", "commits": 10 }
    #             ]
    #         }

    #     data["nodes"] = nodes
    #     data["links"] = links

    #     return data


class KospexData:
    """
    Data wrangling DSL like functions for Kospex database schema
    """

    def __init__(self, kospex_db=None):
        if kospex_db is None:
            raise ValueError(
                "KospexData requires a kospex_db argument; "
                "pass the Database from KospexQuery.kospex_db"
            )
        self.kospex_db = kospex_db
        self.params = []
        self.from_tables = []
        self.delete_statement = False
        self.select_columns = []
        self.where_clause = []
        self.group_by_columns = []
        self.order_by_columns = []
        self.limit_clause = None

    def get_bind_parameters(self):
        """Return the bind parameters for the query"""
        return self.params

    def where_join(self, table, column, join_table, join_column):
        """Join two tables on a column"""
        # Check the tables exist in the live schema
        valid = get_kospex_tables(self.kospex_db)
        for t in (table, join_table):
            if t not in valid:
                raise ValueError(f"Table '{t}' is not a known Kospex table")

        # Check the columns are valid SQL names
        for col in (column, join_column):
            if not self.is_valid_sql_name(col):
                raise ValueError(f"Column '{col}' is not a valid SQL name")

        # Add the join to the query
        self.where_clause.append(f"{table}.{column} = {join_table}.{join_column}")

    def where(self, column, operator, value):
        """Add a where clause to the query"""
        ops = ["=", "<>", ">", "<", ">=", "<=", "LIKE", "NOT LIKE"]
        if operator not in ops:
            raise ValueError(f"Operator '{column}' is not a valid operator in\n{', '.join(ops)}")

        if not self.is_valid_sql_name(column):
            raise ValueError(f"Column '{column}' is not a valid SQL name")

        self.where_clause.append(f"{column} {operator} ?")
        self.params.append(value)

    def limit(self, limit: Optional[int] = None):
        """Add a limit clause to the query"""
        if limit is not None:
            self.limit_clause = f"LIMIT {limit}"

    def where_dependency(self):
        """HACK to add the tech_type"""
        # self.where_clause.append("tech_type LIKE '%dependency%'")
        self.where_clause.append("tech_type LIKE '%|dependencies|%'")

    def where_tag(self, tag):
        """
        Add a where clause to the query for tag, also called tech type

        tech_type holds tags pipe-delimited and pipe-terminated
        (`|Git|GitHub|dependencies|`), so matching one tag is LIKE '%|tag|%'.

        The tag is bound, not interpolated. It used to be formatted into the
        clause text behind an `^[a-zA-Z-]+$` allowlist which stood in for the
        binding it lacked, and that allowlist rejected real tags: `.NET`,
        `ASP.NET`, `Azure DevOps`, `C#`, `Claude Code`, `Visual Studio` and
        `llms.txt` are 7 of the 63 tags in live data. Binding the value fixes
        both -- any tag is queryable, and no caller value reaches the SQL text.

        With the value bound, the remaining check is no longer load bearing for
        safety, so it checks something useful instead: that the caller asked for
        a tag that exists. `panopticas.get_tags()` is the vocabulary, derived
        from the detection rules rather than hand-maintained. It is called per
        use rather than cached -- it is a set comprehension over the rule
        tables, measured at 0.03 ms.

        The comparison is case-insensitive. SQLite's LIKE is itself ASCII
        case-insensitive, so a case-sensitive gate would reject spellings that
        would have matched anyway, and panopticas recases tags between releases
        (`eslint` became `ESLint` in 0.0.21). The caller's spelling is kept in
        the pattern rather than canonicalised, since LIKE matches either way.

        A tag panopticas has *retired* is accepted too (#317): rows recorded
        before the rename still carry it, so a query for it has real answers.
        On live data that is `Claude Code`, renamed to brand-level `Claude`.
        The vocabulary is get_tags() plus retired_tags(); anything else is
        still rejected.
        """
        if not isinstance(tag, str) or not tag:
            raise ValueError(f"Tag '{tag}' must be a non-empty string")

        known = {t.lower() for t in Panopticas.get_tags()}
        known |= {t.lower() for t in retired_tags()}
        if tag.lower() not in known:
            raise ValueError(
                f"Tag '{tag}' is not a known tag "
                f"(panopticas.get_tags() lists {len(known)})"
            )

        # A bound LIKE pattern still honours % and _, so escape them (and the
        # escape character itself) and declare ESCAPE. Without this a tag
        # containing `_` silently matches tags it is not.
        pattern = tag
        for char in ("\\", "%", "_"):
            pattern = pattern.replace(char, f"\\{char}")

        self.where_clause.append(r"tech_type LIKE ? ESCAPE '\'")
        self.params.append(f"%|{pattern}|%")

    def where_org_key(self, org_key):
        """Use parse the org_key and set the required where fields
        _git_server  and _git_owner"""

        # No "~" guard: silently skipping the filter meant a malformed org_key
        # returned every row rather than none. _org_key_parts raises instead.
        server, org = _org_key_parts(org_key)
        self.where("_git_server", "=", server)
        self.where("_git_owner", "=", org)

    def where_commit_filename(self, repo_id=None, file_path=None):
        """
        Add a where clause to the query for commit_files table
        """
        # The basic logic is a join between commits and commit_files
        # HASH in ( SELECT hash FROM commit_files WHERE _repo_id = ? AND file_path = ? )
        # so we need to do a subselect where the hash is in the commit_files table
        # and the file_path matches the file_path parameter in the commit_files table
        raw_sql = """
        hash IN ( SELECT hash FROM commit_files WHERE _repo_id = ? AND file_path = ? )
        """
        self.where_clause.append(raw_sql)
        self.params.append(repo_id)
        self.params.append(file_path)

    def from_table(self, *tables):
        """Add a table to the query"""
        valid = get_kospex_tables(self.kospex_db)
        for table in tables:
            if table not in valid:
                raise ValueError(f"Table '{table}' is not a known Kospex table")
            self.from_tables.append(table)

    def valid_table_prefix_select(self, col):
        """Check if a column name has a table prefix"""
        if "." in col:
            parts = col.split(".")

            if len(parts) != 2:
                # raise ValueError(f"Invalid column name: {col}")
                return False

            if parts[0] not in get_kospex_tables(self.kospex_db):
                return False

            if not self.is_valid_sql_name(parts[1]):
                # raise ValueError(f"Column '{parts[1]}' is not a valid SQL name")
                return False

            # If we've got here, we're good to add this select column
            # self.select_columns.append(col)
            return True
        else:
            return False

    def delete(self):
        """Set the query to delete data"""
        self.delete_statement = True
        if self.select_columns:
            raise ValueError("Cannot delete and select columns in the same query")

    def select(self, *columns):
        """Add a column to the query"""
        if self.delete_statement:
            raise ValueError("Cannot delete and select columns in the same query")

        for col in columns:
            if self.is_valid_sql_name(col):
                self.select_columns.append(col)
            else:
                raise ValueError(f"Column '{col}' is not a valid SQL name")

    def select_raw(self, raw_column):
        """HACK - add a raw column to the query"""
        self.select_columns.append(raw_column)

    def extract_select_function_parts(self, sql_string):
        """Regular expression pattern to match SQL function and its argument"""
        pattern = r"^(\w+)\(([^)]+)\)$"

        # Find matches using the regular expression
        match = re.match(pattern, sql_string)
        if match:
            # Extract function name and argument
            function_name, argument = match.groups()
            return function_name, argument

        # Return None if no match is found
        # return None
        # this may not match, and possibly this is just a column rename
        return sql_string, None

    def allowed_sql_function(self, function_name):
        """Check if a function is allowed"""
        return function_name.upper() in ("DISTINCT", "COUNT", "SUM", "MIN", "MAX", "AVG", "LOWER")

    def select_as(self, column_query, alias):
        """Add a column, including aggregate functions to the query as an alias"""
        # TODO - handing only one function at the moment
        function_name, argument = self.extract_select_function_parts(column_query)

        if function_name and argument and self.is_valid_sql_name(alias):
            if self.allowed_sql_function(function_name) and self.is_valid_sql_name(argument):
                self.select_columns.append(f"{function_name}({argument}) AS {alias}")
        # Handle a straight column rename
        elif self.is_valid_sql_name(column_query) and self.is_valid_sql_name(alias):
            self.select_columns.append(f"{column_query} AS {alias}")
        else:
            raise ValueError(f"Invalid column query: '{column_query}' and alias: '{alias}'")

    # Aggregate a timestamp column on the true instant, then format the result
    # back to ISO-8601 in UTC.
    #
    # Commit dates are stored as ISO-8601 text carrying each committer's local
    # UTC offset, and text comparison of ISO-8601 is only valid when every value
    # shares one offset. kospex has 33 distinct offsets, so plain
    # MAX(committer_when) returns the wrong row whenever the true latest commit
    # has a more westerly offset than a near tie (#154).
    #
    # The instant is CAST(strftime('%s', x) AS INTEGER): epoch seconds, with the
    # offset applied, NULL for an unparseable value. It is what unixepoch(x)
    # returns, but unixepoch() needs SQLite 3.38, and a distro-packaged Python
    # uses the system library -- 3.34 on RHEL 9, 3.26 on RHEL 8. The CAST
    # matters: strftime('%s') alone returns TEXT, which sorts as text again.
    #
    # The outer strftime is not decoration: MAX(<epoch>) alone returns an
    # integer, which breaks days_ago() and `new Date()` in the templates. The
    # SQLite bare-column form (SELECT MAX(<epoch>), x) does return the winning
    # row's original string, but its behaviour is undefined with more than one
    # min/max aggregate — and several queries select first_commit and
    # last_commit together — so it can't be the general form.
    #
    # The trade-off is that these aggregates render in UTC rather than the
    # committer's local offset. The raw column keeps the original offset.
    _UTC_ISO = "%Y-%m-%dT%H:%M:%SZ"

    def _select_date_aggregate(self, function_name, column, alias):
        if not self.is_valid_sql_name(column):
            raise ValueError(f"Column '{column}' is not a valid SQL name")
        if not self.is_valid_sql_name(alias):
            raise ValueError(f"Alias '{alias}' is not a valid SQL name")

        self.select_columns.append(
            f"strftime('{self._UTC_ISO}', "
            f"{function_name}(CAST(strftime('%s', {column}) AS INTEGER)), 'unixepoch') AS {alias}"
        )

    def select_latest_date(self, column, alias):
        """Select the most recent value of a timestamp column, as ISO-8601 UTC.

        Use instead of select_as("MAX(committer_when)", ...) — see the note
        above on why text comparison of these values is wrong.
        """
        self._select_date_aggregate("MAX", column, alias)

    def select_earliest_date(self, column, alias):
        """Select the earliest value of a timestamp column, as ISO-8601 UTC."""
        self._select_date_aggregate("MIN", column, alias)

    def order_by_date(self, column, direction="DESC"):
        """Order by a timestamp column on the true instant, not on its text.

        Use instead of order_by() for any *_when column.
        """
        direction = direction.upper()
        if direction not in ("ASC", "DESC"):
            raise ValueError(f"Invalid direction: '{direction}' must be ASC or DESC")
        if not self.is_valid_sql_name(column):
            raise ValueError(f"Column '{column}' is not a valid SQL name")

        self.order_by_columns.append(f"CAST(strftime('%s', {column}) AS INTEGER) {direction}")

    def select_git_details(self):
        """
        Select all the git metadata _repo_id, _git_server, _git_owner, _git_repo
        """
        self.select("_repo_id")
        self.select("_git_server")
        self.select("_git_owner")
        self.select("_git_repo")

    def has_parentheses(self, string):
        """
        Check if a string has a pair of parentheses.

        :param string: A string to check for parentheses.
        :return: True if the string contains a pair of parentheses, False otherwise.
        """
        # Check for the presence of both opening and closing parentheses
        return "(" in string and ")" in string

    def parse_expression_with_regex_exact(self, expression):
        """
        Parse an expression using regular expressions and return the values of the functions,
        including the exact match of the arguments with parentheses.

        :param expression: A string representing the function expression.
        :return: A dictionary with the function names as keys and their arguments as values.
        """

        # Regular expression pattern to capture functions and their arguments, including parentheses
        # pattern = r'(\w+)\(((?:[^()]|\([^)]*\))*)\)'
        pattern = r"^([^()]*)\(((?:[^()]|\([^)]*\))*)\)"

        # Find the first match in the expression (assuming there's only one main function to parse)
        match = re.search(pattern, expression)

        # Convert match to a dictionary
        if match:
            parsed_function = {"function": match.group(1), "value": match.group(2)}
        else:
            parsed_function = {}

        return parsed_function

    def validate_nested_expressions(self, s):
        """
        Validate that a string with parentheses uses allowed keywords only.
        """
        # Check for the presence of both opening and closing parentheses
        if not self.has_parentheses(s):
            return False
        sql = s

        while self.has_parentheses(sql):
            # res = parse_expression_with_regex_exact(sql)
            result = self.parse_expression_with_regex_exact(sql)
            function = result.get("function")
            value = result.get("value")

            # Check if the function name is allowed
            if function and not self.allowed_sql_function(function):
                # print(f"Invalid function: {function}")
                return False

            # if self.has_parentheses(res["value"]):
            if self.has_parentheses(value):
                # print(f"valid nested expression {value}")
                sql = value
            else:
                # print(f"Checking if {value} is a valid sql name")
                if self.is_valid_sql_name(value):
                    break

        return True

    def group_by(self, *columns, lower=None):
        """Add a column to the query"""
        for col in columns:
            if self.is_valid_sql_name(col):
                if lower:
                    self.group_by_columns.append(f"LOWER({col})")
                else:
                    self.group_by_columns.append(col)

    def order_by(self, column, direction="DESC"):
        """Add a column to the query"""
        direction = direction.upper()
        if direction not in ("ASC", "DESC"):
            raise ValueError(f"Invalid direction: '{direction}' must be ASC or DESC")
        if self.is_valid_sql_name(column):
            self.order_by_columns.append(f"{column} {direction}")

    def is_valid_sql_name(self, name):
        """Check if a name is a valid SQL name for table or column names"""

        # List of simplified SQL reserved keywords
        reserved_keywords = {
            "SELECT",
            "UNION",
            "FROM",
            "WHERE",
            "DROP",
            "INSERT",
            "UPDATE",
            "DELETE",
            "TABLE",
            "COLUMN",
        }

        # Check if the name is a wildcard
        if name == "*":
            return True

        if self.valid_table_prefix_select(name):
            tbl, col = name.split(".")
            name = col

        # Check if the name is a reserved keyword
        if name.upper() in reserved_keywords:
            # raise ValueError(f"Invalid name: '{name}' is a reserved SQL keyword.")
            # TODO - log this instead of print
            log.warning("Invalid name: '%s' is a reserved SQL keyword.", name)
            return False

        # Regular expression for valid SQL table/column names
        # Starts with a letter or underscore, followed by letters, digits, or underscores
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            # TODO .. check for valid table prefix and return an error for that
            # We can get this error for a NOT_EXIST_TBL.col
            # TODO - log this instead of print
            # raise ValueError(f"Invalid name: '{name}' does not match SQL naming conventions.")
            log.warning("Invalid name: '%s' does not match SQL naming conventions.", name)
            return False

        # Optional: Check for length limits (default: 64 characters)
        if len(name) > 64:
            # raise ValueError(f"Invalid name: '{name}' exceeds the maximum allowed length.")
            # TODO - log this instead of print
            log.warning("Invalid name: '%s' exceeds the maximum allowed length.", name)
            return False

        return True

    def set_params_by_id(self, id_params=None, request_id=None):
        """
        Set common where clauses from a request_id string or params dict.

        Args:
            id_params: Dict with keys like repo_id, org_key, or server
            request_id: String that will be parsed using KospexWeb.get_id_params()

        If request_id is provided, it takes precedence and is parsed first.
        Falls back to id_params dict if request_id is not provided.

        Callers often pass their full kwargs, which can include non-scope keys
        (display flags like 'db', filters like 'email'). Only the scope keys below
        are considered, and only when they hold a non-empty string - CLI flags such
        as list-repos' -repo_id are booleans and must not be read as a repo id.
        No recognised scope means "all scope".
        """
        # If request_id string is provided, parse it to get params
        if request_id:
            from kospex_web import get_id_params
            id_params = get_id_params(request_id)

        # If we still don't have params, nothing to do (caller wants "all scope")
        if not id_params:
            return

        scope = {
            key: value
            for key, value in id_params.items()
            if key in ("repo_id", "org_key", "server")
            and isinstance(value, str)
            and value
        }

        if repo_id := scope.get("repo_id"):
            self.where("_repo_id", "=", repo_id)
        elif org_key := scope.get("org_key"):
            self.where_org_key(org_key)
        elif server := scope.get("server"):
            self.where("_git_server", "=", server)

    def group_name_where_subselect(self, group_name):
        """Add a subselect where clause to the query"""

        # if not self.is_valid_sql_name(column):
        #    raise ValueError(f"Column '{column}' is not a valid SQL name")

        subselect_where = f""" _repo_id IN ( SELECT _repo_id FROM {KospexSchema.TBL_GROUPS} WHERE group_name = ? )"""

        self.where_clause.append(subselect_where)
        self.params.append(group_name)

    def generate_sql(self, line=None):
        """Generate the SQL for the query"""
        # The line will be used to add an extra carriage return if we want to print things.
        line_end = " "
        if line:
            line_end = "\n"

        sql = ""

        if self.delete_statement:
            sql = "DELETE "
        else:
            sql = "SELECT "
            if self.select_columns:
                sql += ", ".join(self.select_columns)
            else:
                sql += "*"
            sql += line_end

        sql += "FROM "
        sql += ", ".join(self.from_tables)
        sql += line_end

        if self.where_clause:
            sql += "WHERE "
            sql += " AND ".join(self.where_clause)
            sql += line_end

        if self.group_by_columns:
            sql += "GROUP BY "
            sql += ", ".join(self.group_by_columns)
            sql += line_end

        if self.order_by_columns:
            sql += "ORDER BY "
            sql += ", ".join(self.order_by_columns)

        if self.limit_clause:
            sql += " " + self.limit_clause
            sql += line_end

        return sql

    def execute(self):
        """Execute the query"""
        if not self.kospex_db:
            raise ValueError("No KospexDB object set")

        results = []
        data = []

        if self.delete_statement:
            res = self.kospex_db.execute(self.generate_sql(), self.params)
            if res:
                results = res.rowcount
            # TODO check why we need to commit here
            # Didn't delete rows unless we did this
            self.kospex_db.conn.commit()
        else:
            data = self.kospex_db.query(self.generate_sql(), self.params)

        # we'll only get data on a read
        # deletes won't return anything
        if data:
            for row in data:
                results.append(row)

        return results
