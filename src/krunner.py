#!/usr/bin/env python3
"""
This is the kospex runner tool - run the same command or queries on all repos.
"""

import glob
import os
import os.path
import re
import shlex
import shutil
import sqlite3
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from itertools import count

import click
from click.types import BOOL
from rich.console import Console
from rich.table import Table
from rich.text import Text

import kospex.authorship as KospexAuthorship
import kospex_rebuild as KospexRebuild
import kospex_schema as KospexSchema
import kospex_utils as KospexUtils
import kospex_web as KospexWeb
import krunner_utils as KrunnerUtils
from kospex_core import Kospex, RepoPathConflict
from kospex_query import KospexQuery
from kospex_dependencies import KospexDependencies
from kospex_git import KospexGit
from kospex_utils import KospexTimer
from kospex.assessment_types import AssessmentTypes
from kospex.db.migrator import warn_if_behind
from kospex.habitat_config import HabitatConfig
from kospex.extractors.workflows import extract_workflow_actions
from kospex.extractors.pnpm import extract_pnpm_lock
from kospex.extractors.registry import resolve_parser
from kospex.dependencies.file_types import known_type_labels, type_label
from kospex.osi_extract import extract_repo

# Initialize Kospex environment with logging
KospexUtils.init(create_directories=True, setup_logging=True, verbose=False)
kospex = Kospex()
# markup=False: values printed here come from git metadata (author emails,
# remote URLs, repo_ids). Rich would parse them as markup (CWE-150), so style
# with style= or rich.text.Text instead of [tags].
console = Console(markup=False)

# Get logger using the new centralized logging system
log = KospexUtils.get_kospex_logger("krunner")


@click.group()
def cli():
    """krunner (Kospex Runner) is a utility for running shell commands on multiple git repos.

    For documentation on how commands run `krunner COMMAND --help`.

    See also https://kospex.io/krunner

    """
    # krunner osi writes dependency_data.resolution, absent on a behind DB.
    warn_if_behind(kospex.kospex_db)


def get_repos(request_id):
    """
    Help function get repos filtered by request_id (server, org_key or repo_id)
    """
    params = {}
    if request_id:
        params = KospexWeb.get_id_params(request_id)

    return kospex.kospex_query.get_repos(**params)


def extract_dependency_file(extractor, full_path, repo_id, provider, file_hash, kdeps):
    """Parse one dependency file via its registry entry and stamp the row fields.

    Extracted from `osi` so it is reachable without a synced database — a test
    that re-implements this loop body proves nothing about the code that runs.

    Every row must carry the SAME keys. write_dict_to_csv takes its header from
    data[0] alone and DictWriter raises on a later row with extra keys, so a repo
    mixing (say) requirements.txt with pnpm-lock.yaml would fail the CSV write.
    The parsers return very different shapes — 3 keys from
    parse_pip_requirements_file against the 11-key template from the extractors/
    modules — so uniformity is produced here rather than assumed.
    """
    parser = resolve_parser(extractor, {"KospexDependencies": kdeps})
    reqs = parser(full_path)

    for req in reqs:
        req["_repo_id"] = repo_id
        req["hash"] = file_hash
        req["file_path"] = provider
        # package_type doubles as the deps.dev system name — pypi / npm / go /
        # nuget all resolve there — so the old ecosystem -> eco_to_type
        # round-trip is gone along with the mapping it could drift from.
        req["package_type"] = extractor.package_type
        req.setdefault("requirements_type", "direct")
        req.setdefault("extras", "")
        req.setdefault("ecosystem", extractor.package_type)
        # Install state (#227). setdefault, so a lockfile parser that CAN answer
        # keeps its real values while a manifest parser that cannot gets None ->
        # NULL. A manifest declares intent, not install state: requirements.txt
        # cannot say whether a package runs an install script, and claiming False
        # would assert something the file does not say.
        req.setdefault("is_dev", None)
        req.setdefault("is_optional", None)
        req.setdefault("runs_install_script", None)
        req.setdefault("declared_scope", None)

    return reqs


# requirements_type as the parsers report it -> the DB package_use value.
#
# The same object `kospex sca` uses, not a copy of it, so osi rows reconcile
# with the rows sca writes for the same file. This was two tables with a comment
# asking them to mirror each other; they diverged on the fallback, which is the
# one case a comment cannot keep in step. See KospexSchema.REQ_TO_PACKAGE_USE.
_REQ_TO_USE = KospexSchema.REQ_TO_PACKAGE_USE


# How often enrichment reports progress, in packages. Low enough that a slow
# repository shows movement within a few seconds of real time at the ~0.33s per
# lookup measured against deps.dev; high enough that 1101 packages produce ~22
# lines rather than 1101.
ENRICH_PROGRESS_EVERY = 50


def enrich_dependency_records(results, kdeps, echo=None, progress=None, enrich=True):
    """Add deps.dev data and canonical DB values to pooled osi records.

    Extracted from `osi` so it is reachable without a synced database — the
    version passed to the lookup is ecosystem-dependent and that is not
    something a test should have to drive a whole CLI command to check.

    `clean_version_spec` is given the package_type: a leading `v` is decoration
    in npm and pypi but part of a Go module version, and deps.dev 404s on a Go
    version without it.

    `progress` reports how far along the lookups are (#224). Each one is an HTTPS
    round trip, ~0.33s measured, and nothing used to be logged for a *successful*
    lookup -- only the unresolved branches of depsdev_record call log.info. So a
    repository whose packages all resolve was completely silent for however long it
    took, and one real run went 12+ minutes with no output, indistinguishable from
    a hang until the process was stack-sampled.

    The size of the work is reported BEFORE the first lookup, because that single
    line is what makes the duration explicable. Progress then comes every
    ENRICH_PROGRESS_EVERY packages rather than per package.

    enrich=False contacts nothing -- no deps.dev lookup, no Maven BOM fetch --
    and records each row as parsed but not checked (not_checked_fields()).
    """
    if not enrich:
        for d in results:
            d.update(KospexDependencies.unlooked_fields(
                d.get("package_type"), d.get("package_name")))
            # Same keys as an enriched row, empty: the CSV header is row 0's.
            d.update(KospexDependencies.empty_behind_fields())
            d["package_use"] = _REQ_TO_USE.get(
                d.get("requirements_type", ""), KospexSchema.PACKAGE_USE_UNKNOWN)
        return results

    def _say(message):
        if not progress:
            return
        try:
            progress(message)
        except Exception as e:                   # noqa: BLE001
            # Reporting is bookkeeping and must not cost the enrichment. A broken
            # logging sink should not lose a repository's advisory data.
            log.warning("could not report enrichment progress: %s", e)

    total = len(results)
    if total:
        _say(f"enriching {total} package{'' if total == 1 else 's'} from deps.dev")

    # Versions an imported Maven BOM supplies to blank-version rows (tier 3).
    # package_version keeps the declared blank; resolved_version records this.
    bom_versions = kdeps.maven_bom_versions(results)

    for position, d in enumerate(results, start=1):
        # The BOM version first, then the declared range's floor (#379); the
        # same helper as `kospex sca`, so the two scan paths cannot drift.
        deps_rec, cleaned_version = kdeps.lookup_dependency(
            d["package_type"], d["package_name"], d["package_version"],
            bom_version=bom_versions.get(position - 1))
        if echo:
            echo(KospexDependencies.summary_line(d))
        d["versions_behind"] = deps_rec.get("versions_behind")   # int or None, no "Unknown"
        d["advisories"] = deps_rec.get("advisories")
        d["resolution"] = deps_rec.get("resolution")
        # resolved_version is the version the numbers above are for: deps.dev's
        # spelling when it resolved, else what was sent. lookup_dependency()
        # decides, for both scan paths, so they cannot drift apart. (Migration
        # 0006 said "the version sent"; docs/data-schemas.md has the current
        # definition.)
        d["resolved_version"] = cleaned_version
        published = deps_rec.get("published_at", None)
        if published:
            d["published_at"] = published.split("T")[0]
        else:
            d["published_at"] = "Unknown"
        # NULL, not "", when the type is unmapped: "" is indistinguishable from
        # a parser that reported no requirements_type at all, which is how
        # `peer` and `optional` went unnoticed in 497 rows.
        d["package_use"] = _REQ_TO_USE.get(
            d.get("requirements_type", ""), KospexSchema.PACKAGE_USE_UNKNOWN)
        # The upgrade path to the latest release. CSV only: save_dependencies()
        # strips these (_NON_SCHEMA_FIELDS). Last, so they are the CSV's last
        # columns and a reader indexing the earlier ones is unaffected. On every
        # row, None when not measured: write_dict_to_csv takes its header from
        # row 0, and DictWriter raises on a later row with extra keys.
        for field in KospexDependencies.BEHIND_FIELDS:
            d.pop(field, None)
            d[field] = deps_rec.get(field)

        # Not on the final package: the caller's own per-repo line reports the
        # total immediately afterwards, so a "312 of 312" here would just repeat it.
        if position % ENRICH_PROGRESS_EVERY == 0 and position != total:
            _say(f"  {position} of {total} packages")

    return results


@cli.command("repos")
@click.option("-file", required=False, type=click.Path(), help="filename of clone urls to check.")
@click.argument("request_id", required=False, type=click.STRING)
def repos(file, request_id):
    """
    List repos in the kospex db.
    Optionally, provide a filter of
    server (e.g. github.com)
    org_key github.com~kospex (SERVER~OWNER)
    or a repo_id
    github.com~kospex~panopticas (SERVER~OWNER~REPO)
    """
    # repos = get_repos(request_id)
    params = KospexWeb.get_id_params(request_id)
    repos = kospex.kospex_query.get_repos(**params)

    table = Table(title="Repositories")
    table.add_column("repo_id", justify="left", style="cyan", no_wrap=True)
    table.add_column("file_path", style="magenta")
    count = 0

    for r in repos:
        table.add_row(r["_repo_id"], r["file_path"])
        count += 1

    console.print(table)
    console.print(f"Total repos: {count}")


def _scope_options(f):
    """REPO_ID | -all | -org ORG_KEY | -server SERVER, as `kospex rebuild` takes."""
    f = click.option("-server", default=None, help="Every repo on a git server, e.g. github.com")(f)
    f = click.option("-org", "org_key", default=None,
                     help="Every repo in an ORG_KEY, e.g. github.com~kospex")(f)
    f = click.option("-all", "all_repos", is_flag=True, default=False,
                     help="Every repo in the DB.")(f)
    f = click.argument("repo_id", required=False, type=click.STRING)(f)
    return f


def _resolve_people_scope(repo_id, all_repos, org_key, server):
    """The repos in scope, or a UsageError that says what to do instead."""
    try:
        repos = KospexRebuild.resolve_scope(kospex.kospex_query, repo_id=repo_id,
                                            all_repos=all_repos, org_key=org_key,
                                            server=server)
    except ValueError as e:
        raise click.UsageError(str(e))
    if repos:
        return repos
    if repo_id:
        # The old command took a server or org positionally; say how to now.
        if KospexUtils.parse_org_key(repo_id):
            raise click.UsageError(
                f"'{repo_id}' is not a repo_id in the kospex DB. For an org use -org {repo_id}")
        if "~" not in repo_id:
            raise click.UsageError(
                f"'{repo_id}' is not a repo_id in the kospex DB. For a server use -server {repo_id}")
        raise click.UsageError(f"'{repo_id}' is not a repo_id in the kospex DB.")
    scope = "-all" if all_repos else f"-org {org_key}" if org_key else f"-server {server}"
    raise click.UsageError(f"No repos in scope for {scope}.")


@cli.command("file-metadata")
@_scope_options
@click.option(
    "-force",
    is_flag=True,
    default=False,
    help="Rebuild even when the HEAD commit and the panopticas and scc versions "
         "are unchanged since the last rebuild. (Default: False)",
)
@click.option(
    "-strict", is_flag=True, default=False, help="Exit non-zero if any repo errored. (Default: False)"
)
@click.pass_context
def file_metadata(ctx, repo_id, all_repos, org_key, server, force, strict):
    """
    Rebuild the file metadata (language, tags, size, complexity) for each repo in scope.

    Give exactly one scope: a REPO_ID, -all, -org ORG_KEY or -server SERVER. With
    none, this help is shown and nothing runs: on a large estate -all takes hours.

    A repo is rebuilt only when its HEAD commit, or the installed panopticas or
    scc version, differs from the last rebuild. Run it after upgrading panopticas
    to tag the files it newly recognises. -force rebuilds regardless.

    Reads each repo's clone on disk, so a clone that has moved is reported and
    skipped. A repo that fails does not stop the others.
    """
    if not (repo_id or all_repos or org_key or server):
        click.echo(ctx.get_help())
        ctx.exit(2)

    repos = _resolve_people_scope(repo_id, all_repos, org_key, server)
    errors = KrunnerUtils.RunErrors(logger=log, console=console)
    rebuilt = up_to_date = 0

    # Written for a run nobody watches. The reason each repo was rebuilt or
    # skipped is in kospex.log (Kospex.file_metadata); failures are in this log
    # through RunErrors.
    scope = repo_id or ("-all" if all_repos else f"-org {org_key}" if org_key else f"-server {server}")
    log.info("file-metadata starting: %d repos, %s%s", len(repos), scope, ", force" if force else "")

    for r in repos:
        repo = r["_repo_id"]
        path = r["file_path"]
        console.log(f"{repo}\t{path}")
        if not path or not os.path.isdir(path):
            errors.add(KrunnerUtils.MISSING_CLONE, repo, f"no local clone at {path}")
            continue
        try:
            files = kospex.file_metadata(path, force=force)
        except Exception as exc:  # one bad repo must not stop the rest
            errors.add(type(exc).__name__, repo, f"could not rebuild file metadata ({exc})")
            continue
        # file_metadata() returns no rows for a repo it skipped as up to date.
        if files:
            rebuilt += 1
            log.info("file-metadata %s: rebuilt, %d files", repo, len(files))
            console.log(f"Metadata collected for # of Files: {len(files)}")
        else:
            up_to_date += 1
            log.info("file-metadata %s: up to date", repo)

    summary = f"{rebuilt} rebuilt, {up_to_date} up to date, {len(errors)} failed of {len(repos)} repos"
    log.info("file-metadata: %s", summary)
    console.print(f"\n{summary}\n")
    if error_summary := errors.summary_table():
        console.print(error_summary)
        console.print()

    if strict and errors:
        sys.exit(1)


@cli.command("branches")
@click.option("-save", is_flag=True, default=False, help="Save to kospex DB. (Default: False)")
@click.option("-csv", is_flag=True, default=False, help="Save to CSV file. (Default: False)")
@click.option("-verbose", is_flag=True, default=False, help="Verbose output. (Default: False)")
@click.option(
    "-strict", is_flag=True, default=False, help="Exit non-zero if any repo errored. (Default: False)"
)
@click.argument("request_id", required=False, type=click.STRING)
def branches(save, csv, verbose, strict, request_id):
    """
    Update the current branches for the in-scope repos.
    """
    repos = get_repos(request_id)
    results = []
    errors = KrunnerUtils.RunErrors(logger=log, console=console)

    for r in repos:
        # The recorded clone can be gone (deleted, moved, or a throwaway path).
        # Skip it rather than aborting the run for every remaining repo.
        repo_path = r["file_path"]
        if not repo_path or not os.path.isdir(repo_path):
            errors.add(KrunnerUtils.MISSING_CLONE, r["_repo_id"], f"no local clone at {repo_path}")
            continue

        kgit = KospexGit()
        kgit.set_repo(repo_path)
        obs = kgit.new_observation("BRANCHES", "REPO")

        try:
            branches = KospexGit.get_branches(repo_path)
        except (subprocess.CalledProcessError, OSError) as exc:
            errors.add(
                KrunnerUtils.GIT_ERROR, r["_repo_id"], f"could not read branches in {repo_path} ({exc})"
            )
            continue

        obs.raw = branches
        obs.format = "INTEGER"
        obs.data = len(branches)

        entry = {
            "repo_id": r["_repo_id"],
            "branches": obs.data,
            "file_path": r["file_path"],
        }
        results.append(entry)

        console.log(f"{r['_repo_id']}\t{r['file_path']}")
        # if verbose:
        #     console.log(f"# Branches: {len(branches)}")
        #     console.log(branches)
        #     console.log("Observation:")
        #     console.log(obs)

        if save:
            existing_obs = kospex.kospex_query.get_single_observation(
                r["_repo_id"], obs.observation_key, obs.hash, obs.file_path
            )
            if existing_obs:
                console.log(
                    f"Existing repo size exists for this hash and repo_id {r['_repo_id']}",
                    style="dark_orange",
                )
                console.log(f"Existing observation UUID: {existing_obs}")
            else:
                kospex.kospex_query.add_observation(obs.to_dict())

    table = Table(title="Repo Branches")
    table.add_column("Repo ID", justify="left", style="cyan", no_wrap=True)
    table.add_column("# Branches", style="magenta", justify="right")

    for r in results:
        table.add_row(r["repo_id"], str(r["branches"]))

    console.print(table)

    console.print(f"\nTotal number of repositories checked: {len(results)}\n")

    if error_summary := errors.summary_table():
        console.print(error_summary)
        console.print()

    if csv:
        filename = "branches.csv"
        console.log(f"Writing {len(results)} repo sizes to {filename}")
        KrunnerUtils.write_dict_to_csv(filename, results)

    if strict and errors:
        sys.exit(1)


# repo-size defaults (-top, -heavy-ratio): how many of the largest repos to list,
# and the .git-to-checkout ratio at or above which a large repo is history-heavy.
REPO_SIZE_TOP_N = 10
HISTORY_HEAVY_RATIO = 10


def git_ratio(git_kb, workspace_kb):
    """
    Size of .git relative to the checkout (e.g. 32.0 = history is 32x the code).

    Returns None when the checkout is empty, where the ratio is unbounded.
    """
    if workspace_kb <= 0:
        return None
    return round(git_kb / workspace_kb, 2)


def format_git_ratio(ratio):
    """Display form of git_ratio(): '32.0x', or 'n/a' for an empty checkout."""
    return "n/a" if ratio is None else f"{ratio:,.1f}x"


def _percentiles_kb(sizes_kb):
    """P25, P75 and P90 of sizes_kb, using statistics.quantiles(method="inclusive")."""
    if not sizes_kb:
        return 0, 0, 0
    if len(sizes_kb) == 1:
        # quantiles() needs two data points on Python 3.12
        return sizes_kb[0], sizes_kb[0], sizes_kb[0]
    q = statistics.quantiles(sizes_kb, n=100, method="inclusive")
    return q[24], q[74], q[89]


def repo_size_summary(results, top_n=REPO_SIZE_TOP_N, heavy_ratio=HISTORY_HEAVY_RATIO):
    """
    Summarise repo-size results. Sizes come from `du -sk`, so are in kilobytes.

    Each result needs total_size, git_size, workspace_size and repo_id.
    Returns a dict of the summary figures (sizes in MB/GB, shares as 0-1
    fractions), the largest top_n results, and the history-heavy results:
    above P75 in size with a .git ratio of heavy_ratio or more (an empty
    checkout counts as history-heavy).
    """
    sizes_kb = [r["total_size"] for r in results]
    total_kb = sum(sizes_kb)
    git_kb = sum(r["git_size"] for r in results)
    p25, p75, p90 = _percentiles_kb(sizes_kb)

    by_size = sorted(results, key=lambda r: r["total_size"], reverse=True)
    top = by_size[:top_n]

    def history_heavy(r):
        ratio = git_ratio(r["git_size"], r["workspace_size"])
        return r["total_size"] > p75 and (ratio is None or ratio >= heavy_ratio)

    return {
        "repos": len(sizes_kb),
        "total_mb": total_kb / 1024,
        "total_gb": total_kb / 1024**2,
        "mean_mb": total_kb / len(sizes_kb) / 1024 if sizes_kb else 0,
        "p25_mb": p25 / 1024,
        "median_mb": statistics.median(sizes_kb) / 1024 if sizes_kb else 0,
        "p75_mb": p75 / 1024,
        "p90_mb": p90 / 1024,
        "max_mb": top[0]["total_size"] / 1024 if top else 0,
        "max_repo": top[0]["repo_id"] if top else None,
        "top_share": sum(r["total_size"] for r in top) / total_kb if total_kb else 0,
        "git_share": git_kb / total_kb if total_kb else 0,
        "git_gb": git_kb / 1024**2,
        "top": top,
        "heavy_ratio": heavy_ratio,
        "history_heavy": [r for r in by_size if history_heavy(r)],
    }


def print_repo_size_summary(summary):
    """Print the repo-size summary, top repos and history-heavy repos under the table."""
    out = lambda text: console.print(text, markup=False, highlight=False)

    out(f"# Repos: {summary['repos']}")
    if not summary["repos"]:
        return
    out(f"Total repo size: {summary['total_gb']:,.2f} GB ({summary['total_mb']:,.1f} MB)")
    out(f"Mean repo size: {summary['mean_mb']:,.1f} MB")
    out(
        f"P25 / Median / P75: {summary['p25_mb']:,.2f} / "
        f"{summary['median_mb']:,.2f} / {summary['p75_mb']:,.2f} MB"
    )
    out(f"P90: {summary['p90_mb']:,.1f} MB")
    out(f"Max: {summary['max_mb']:,.1f} MB ({summary['max_repo']})")
    top_n = len(summary["top"])
    out(f"Top-{top_n} by size share: {summary['top_share']:.1%} of total")
    out(f".git share: {summary['git_share']:.1%} of total ({summary['git_gb']:,.2f} GB)")

    def repo_line(r):
        ratio = format_git_ratio(git_ratio(r["git_size"], r["workspace_size"]))
        return f"  {r['total_size'] / 1024:>10,.1f} MB  .git {ratio:>7}  {r['repo_id']}"

    out(f"\nTop {top_n} largest repos:")
    for r in summary["top"]:
        out(repo_line(r))

    heavy = summary["history_heavy"]
    out(
        f"\nHistory-heavy repos (above P75 and .git >= {summary['heavy_ratio']:g}x checkout): "
        f"{len(heavy)}"
    )
    for r in heavy:
        out(repo_line(r))


@cli.command("repo-size")
@click.option("-save", is_flag=True, default=False, help="Save to kospex DB. (Default: False)")
@click.option("-csv", is_flag=True, default=False, help="Save to CSV file. (Default: False)")
@click.option("-verbose", is_flag=True, default=False, help="Verbose output. (Default: False)")
@click.option(
    "-top",
    type=click.IntRange(min=1),
    default=REPO_SIZE_TOP_N,
    show_default=True,
    help="How many of the largest repos to list after the summary.",
)
@click.option(
    "-heavy-ratio",
    "heavy_ratio",
    type=click.FloatRange(min=0, min_open=True),
    default=HISTORY_HEAVY_RATIO,
    show_default=True,
    help="Flag repos above P75 in size whose .git is at least this many times the checkout.",
)
@click.argument("request_id", required=False, type=click.STRING)
def repo_size(save, csv, request_id, verbose, top, heavy_ratio):
    """
    View the current repo size for the in-scope repos.
    Calculate total, .git directory and working directory sizes.
    Write the results to the observations table with -save
    """
    repos = get_repos(request_id)
    results = []

    for r in repos:
        console.log(f"\nCalculating {r['_repo_id']} ...\n{r['file_path']}")

        kgit = KospexGit()
        kgit.set_repo(r["file_path"])
        obs = kgit.new_observation("REPO_SIZE", "REPO")
        sizes = KospexGit.get_repo_size(r["file_path"])

        obs.raw = sizes
        obs.format = "INTEGER"
        obs.data = sizes["total"]

        entry = {
            "repo_id": r["_repo_id"],
            "file_path": r["file_path"],
            "total_size": sizes["total"],
            "git_size": sizes["git"],
            "workspace_size": sizes["workspace"],
            "git_ratio": git_ratio(sizes["git"], sizes["workspace"]),
        }
        results.append(entry)

        if verbose:
            console.log(sizes)
            console.log(obs.to_json())

        if save:
            existing_obs = kospex.kospex_query.get_single_observation(
                r["_repo_id"], obs.observation_key, obs.hash, obs.file_path
            )
            if existing_obs:
                console.log(
                    f"Existing repo size exists for this hash and repo_id {r['_repo_id']}",
                    style="dark_orange",
                )
            else:
                kospex.kospex_query.add_observation(obs.to_dict())

    table = Table(title="Repo Size")
    table.add_column("Repo ID", justify="left", style="cyan", no_wrap=True)
    table.add_column("total (Mb)", style="magenta", justify="right")
    table.add_column("total (kb)", style="magenta", justify="right")
    table.add_column(".git (kb)", style="magenta", justify="right")
    table.add_column("workspace (kb)", style="magenta", justify="right")
    table.add_column(".git ratio", style="magenta", justify="right")

    for r in results:
        table.add_row(
            r["repo_id"],
            str(round(r["total_size"] / 1024, 3)),
            str(r["total_size"]),
            str(r["git_size"]),
            str(r["workspace_size"]),
            format_git_ratio(r["git_ratio"]),
        )

    console.print(table)

    print_repo_size_summary(repo_size_summary(results, top_n=top, heavy_ratio=heavy_ratio))

    if csv:
        filename = "repo-sizes.csv"
        console.log(f"Writing {len(results)} repo sizes to {filename}")
        KrunnerUtils.write_dict_to_csv(filename, results)


def _output_options(f):
    """-out FILENAME [-overwrite] | -stdout, and -raw, shared by key-person and bus-factor."""
    f = click.option("-raw", is_flag=True, default=False,
                     help="Write CSV values exactly as stored. By default a value "
                          "starting with = + - @ tab or CR gets a leading ' so a "
                          "spreadsheet cannot run it as a formula.")(f)
    f = click.option("-stdout", "to_stdout", is_flag=True, default=False,
                     help="Write only the CSV, to stdout, instead of the table. "
                          "Progress goes to stderr.")(f)
    f = click.option("-overwrite", is_flag=True, default=False,
                     help="Allow -out to replace an existing file.")(f)
    f = click.option("-out", "out_file", default=None, type=click.Path(dir_okay=False),
                     help="Also write the CSV to this file.")(f)
    return f


def _check_output_options(out_file, overwrite, to_stdout, raw):
    """Validate the output options before any work is done."""
    if out_file and to_stdout:
        raise click.UsageError("Give either -out FILENAME or -stdout, not both.")
    if overwrite and not out_file:
        raise click.UsageError("-overwrite only applies to -out FILENAME.")
    if raw and not (out_file or to_stdout):
        raise click.UsageError("-raw only applies to the CSV: add -out FILENAME or -stdout.")
    if out_file and os.path.exists(out_file) and not overwrite:
        raise click.UsageError(f"{out_file} already exists. Add -overwrite to replace it.")


def _generated_at():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_bot():
    return KospexAuthorship.bot_checker()


def _cell(value, pct=False):
    """A table cell: Text (cells hold git metadata, CWE-150), '-' for blank."""
    if value == "" or value is None:
        return Text("-")
    return Text(f"{value:.1f}%" if pct else str(value))


def _emit_csv(rows, fieldnames, out_file, to_stdout, raw, progress):
    """Write the CSV, spreadsheet-safe unless raw (CSV formula injection, CWE-1236).

    Author emails and repo names are git metadata, which anyone with commit
    access controls, and a CSV is often opened in a spreadsheet.
    """
    safe = not raw
    if to_stdout:
        KrunnerUtils.write_dict_to_csv(sys.stdout, rows, fieldnames,
                                       spreadsheet_safe_cells=safe)
    elif out_file:
        KrunnerUtils.write_dict_to_csv(out_file, rows, fieldnames,
                                       spreadsheet_safe_cells=safe)
        progress.print(f"Wrote {len(rows)} rows to {out_file}")


@cli.command("key-person")
@_scope_options
@click.option("-top", type=click.IntRange(min=1), default=4, show_default=True,
              help="Top N authors of all time, plus any of the top N active authors.")
@click.option("-all-authors", "all_authors", is_flag=True, default=False,
              help="Every author in every repo, instead of the top N.")
@click.option("-days", type=click.IntRange(min=1), default=90, show_default=True,
              help="The active window, in days.")
@_output_options
def key_person(repo_id, all_repos, org_key, server, top, all_authors, days,
               out_file, overwrite, to_stdout, raw):
    """
    Key people (by commits) for each repo in scope.

    Give exactly one scope: a REPO_ID, -all, -org ORG_KEY or -server SERVER.

    For each repo this is what `kospex key-person` shows: the top N authors of
    all time, plus any of the top N active authors (last -days) not already
    listed. Merge commits are counted separately, not as commits.

    Shows a table by default. -out FILENAME also writes the CSV; -stdout writes
    only the CSV, to stdout, for another process to read. CSV columns are fixed:
    repo_id first, numbers without %, and ISO-8601 UTC dates.

    The CSV is safe to open in a spreadsheet: a value starting with = + - @ tab
    or CR gets a leading ' so it cannot run as a formula. -raw writes values
    exactly as stored, for a program that needs them to match the kospex DB.
    """
    _check_output_options(out_file, overwrite, to_stdout, raw)
    progress = Console(markup=False, stderr=True) if to_stdout else console
    repos = _resolve_people_scope(repo_id, all_repos, org_key, server)

    with KospexTimer("key-person query") as timer:
        aggregates = kospex.kospex_query.author_commit_aggregates(
            [r["_repo_id"] for r in repos], days=days)
    log.info("key-person: %d repos, %s", len(repos), timer)

    generated_at = _generated_at()
    is_bot = _is_bot()
    rows = []
    no_commits = 0
    for repo in repos:
        repo_rows = KospexAuthorship.key_person_rows(
            repo, aggregates[repo["_repo_id"]], None if all_authors else top,
            days, generated_at, is_bot)
        if not repo_rows:
            no_commits += 1
        rows.extend(repo_rows)

    if not to_stdout:
        if all_authors:
            title = "Key people (all authors)"
        else:
            title = f"Key people: top {top} all time + top {top} active (last {days} days)"
        table = Table(title=Text(title))
        table.add_column("repo_id", style="cyan", no_wrap=True)
        table.add_column("author", no_wrap=True)
        for header in ["rank", "commits", "merges", "% commits", "active", "% active"]:
            table.add_column(header, justify="right")
        table.add_column("last_commit")
        for r in rows:
            table.add_row(_cell(r["repo_id"]), _cell(r["author"]), _cell(r["rank"]),
                          _cell(r["commits"]), _cell(r["merges"]),
                          _cell(r["pct_commits"], pct=True), _cell(r["active_commits"]),
                          _cell(r["pct_active"], pct=True),
                          _cell(r["last_commit"].split("T")[0]))
        KospexUtils.print_table(table, console)
        if not all_authors:
            # Two lists are merged, so a repo can show more than -top people.
            console.print(
                f"Up to {2 * top} people per repo: the top {top} by commits of all time, "
                f"plus any of the top {top} by active commits (last {days} days) not "
                "already listed. Fewer when the two lists overlap. In the CSV, "
                "in_top_all_time and in_top_active say which list each person is from.")

    _emit_csv(rows, KospexAuthorship.KEY_PERSON_FIELDS, out_file, to_stdout, raw, progress)
    progress.print(f"{len(repos)} repos in scope, {no_commits} with no commits, "
                   f"{len(rows)} key people. Active window: {days} days.")


@cli.command("bus-factor")
@_scope_options
@click.option("-threshold", "threshold", default="50", show_default=True,
              help="Up to 3 comma-separated whole-number percentages, e.g. 50,80.")
@click.option("-days", type=click.IntRange(min=1), default=90, show_default=True,
              help="The active window, in days.")
@_output_options
def bus_factor(repo_id, all_repos, org_key, server, threshold, days,
               out_file, overwrite, to_stdout, raw):
    """
    Bus factor for each repo in scope: the fewest authors whose commits make up
    at least THRESHOLD% of the repo's commits.

    Give exactly one scope: a REPO_ID, -all, -org ORG_KEY or -server SERVER.

    Calculated for all time and for the last -days. Merge commits are not
    counted. A window with no commits has no bus factor (blank, not 0).

    The table shows the bus factor with bots excluded, next to the share of
    commits made by bots. The CSV has both variants (bus_factor_T and
    human_bus_factor_T) for each threshold T.

    Shows a table by default. -out FILENAME also writes the CSV; -stdout writes
    only the CSV, to stdout, for another process to read.

    The CSV is safe to open in a spreadsheet: a value starting with = + - @ tab
    or CR gets a leading ' so it cannot run as a formula. -raw writes values
    exactly as stored, for a program that needs them to match the kospex DB.
    """
    try:
        thresholds = KospexAuthorship.parse_thresholds(threshold)
    except ValueError as e:
        raise click.UsageError(str(e))
    _check_output_options(out_file, overwrite, to_stdout, raw)
    progress = Console(markup=False, stderr=True) if to_stdout else console
    repos = _resolve_people_scope(repo_id, all_repos, org_key, server)

    with KospexTimer("bus-factor query") as timer:
        aggregates = kospex.kospex_query.author_commit_aggregates(
            [r["_repo_id"] for r in repos], days=days)
    log.info("bus-factor: %d repos, %s", len(repos), timer)

    generated_at = _generated_at()
    is_bot = _is_bot()
    rows = [KospexAuthorship.bus_factor_row(repo, aggregates[repo["_repo_id"]], thresholds,
                                            days, generated_at, is_bot)
            for repo in repos]

    if not to_stdout:
        table = Table(title=Text(f"Bus factor, bots excluded (active = last {days} days)"))
        table.add_column("repo_id", style="cyan", no_wrap=True)
        table.add_column("commits", justify="right")
        for t in thresholds:
            table.add_column(f"bf {t}%", justify="right")
        table.add_column("active", justify="right")
        for t in thresholds:
            table.add_column(f"active bf {t}%", justify="right")
        table.add_column("bot %", justify="right")
        table.add_column("last_commit")
        for r in rows:
            table.add_row(
                _cell(r["repo_id"]), _cell(r["commits"]),
                *[_cell(r[f"human_bus_factor_{t}"]) for t in thresholds],
                _cell(r["active_commits"]),
                *[_cell(r[f"active_human_bus_factor_{t}"]) for t in thresholds],
                _cell(r["bot_commit_pct"], pct=True),
                _cell(r["last_commit"].split("T")[0]),
            )
        KospexUtils.print_table(table, console)

    _emit_csv(rows, KospexAuthorship.bus_factor_fields(thresholds), out_file, to_stdout, raw,
              progress)

    inactive = sum(1 for r in rows if not r["active_commits"])
    progress.print(f"{len(repos)} repos in scope, {inactive} with no commits in the "
                   f"last {days} days.")
    for t in thresholds:
        for label, prefix in (("all time", "human_bus_factor"),
                              ("active", "active_human_bus_factor")):
            values = [r[f"{prefix}_{t}"] for r in rows if r[f"{prefix}_{t}"] != ""]
            if values:
                progress.print(f"Median bus factor at {t}% ({label}, bots excluded): "
                               f"{statistics.median(values):g} across {len(values)} repos")


@cli.command("developer-tech")
@click.option("-csv", is_flag=True, default=False, help="Save to CSV file. (Default: False)")
@click.option("-verbose", is_flag=True, default=False, help="Verbose output. (Default: False)")
@click.option("-developers", is_flag=True, default=False, help="Show all developer technologies")
@click.option("-year", is_flag=False, type=click.INT, help="Year to show results for.")
@click.argument("dev", required=False, type=click.STRING)
def developer_tech(csv, verbose, developers, year, dev):
    """
    Show technology for all time, a given developer or a specic year
    """
    results = []

    if dev:
        console.log(f"Showing technology for developer {dev}")
    else:
        console.log("Showing technology for all developers")

    results = []

    # This will be the memory kospex query object
    memory_kq = None

    console.log("Starting loading data to in memory database")
    with KospexTimer("Loading data to in memory database") as load_memory:
        memory_kq = kospex.kospex_query.create_memory_kospex_query(["commits", "commit_files"])
    console.log(f"{load_memory}")

    with KospexTimer("creating indexes") as index_timer:
        memory_kq.kospex_db["commits"].create_index(["hash"])
        memory_kq.kospex_db["commit_files"].create_index(["hash"])
    console.log(f"{index_timer}")

    with KospexTimer("Assessing developer tech in memory") as memory_timer:
        results = memory_kq.developer_tech(author_email=dev, developers=developers, year=year)
    console.log(f"{memory_timer}")

    title_year = ""
    if year:
        title_year = f" for {year}"

    console.print()
    table = Table(title=f"Technology{title_year}")
    table.add_column("Tech", justify="left", style="cyan", no_wrap=True)
    table.add_column("commits", style="magenta", justify="right")
    table.add_column("repos", style="magenta", justify="right")
    table.add_column("Unique files", style="magenta", justify="right")
    table.add_column("Years active", style="magenta", justify="right")
    table.add_column("Last commit", style="bright_black", justify="right")

    display_results = results

    if developers:
        # Run the whole tech stack query again to get the display of tech for the organisation
        all_results = memory_kq.developer_tech()
        display_results = all_results

    for r in display_results:
        table.add_row(
            r["language"],
            str(r["commits"]),
            str(r["repos"]),
            str(r["files"]),
            str(r["years_active"]),
            str(r["last_commit"]),
        )

    console.print(table)

    tech_number = len(results)
    if developers:
        tech_number = len(display_results)

    console.log(f"Technologies found: {tech_number}")

    if developers and not csv:
        console.log("\nWarning: No results for invididual developers shown", style="red")
        console.log("use -csv to export\n", style="red")

    if csv:
        # Determine scope
        scope = "all"
        if year:
            scope = f"all-{year}"

        # Choose assessment type based on output content
        if developers or dev:
            assessment_type = AssessmentTypes.TECH_LANDSCAPE_DEV
        else:
            assessment_type = AssessmentTypes.TECH_LANDSCAPE

        # Generate filename and write to current directory
        filename = AssessmentTypes.generate_filename(assessment_type, scope)
        console.log(f"Writing technology to {filename}")
        KrunnerUtils.write_dict_to_csv(filename, results)

        # Write to assessments directory ONLY for org-wide reports (not individual developer)
        if dev:
            # Individual developer - warn that assessments directory is skipped
            console.log(
                "Individual developer report - not saving to assessments directory",
                style="yellow",
            )
        else:
            # Org-wide or all-developers - save to assessments
            AssessmentTypes.ensure_assessments_dir()
            assessments_path = AssessmentTypes.get_assessments_path(assessment_type, scope)
            console.log(f"Writing technology to {assessments_path}")
            KrunnerUtils.write_dict_to_csv(str(assessments_path), results)


@cli.command("dependencies")
@click.option("-csv", is_flag=True, default=False, help="Save to CSV file. (Default: False)")
def dependencies(csv):
    """
    Show a list of all dependency files
    use -csv to write the results to the csv file dependencies-list.csv
    """
    dependencies = []
    results = []
    # This will be the memory kospex query object
    memory_kq = None

    console.log("Loading data to in memory database ...")
    with KospexTimer("Loading data to in memory database") as load_memory:
        memory_kq = kospex.kospex_query.create_memory_kospex_query(
            ["commit_files", "file_metadata", "repos"]
        )
    console.log(f"Loaded tables to memory db {load_memory}")

    console.log("Creating indexes ...")
    with KospexTimer("creating indexes") as index_timer:
        # memory_kq.kospex_db["commits"].create_index(['hash'])
        # memory_kq.kospex_db["commit_files"].create_index(['hash'])
        memory_kq.kospex_db["commit_files"].create_index(["committer_when"])
    console.log(f"{index_timer}")

    with KospexTimer("Grabbing all dependencies from memory DB") as memory_timer:
        dependencies = memory_kq.get_dependency_files()
        # results = memory_kq.developer_tech(author_email=dev,developers=developers)
    console.log(f"{memory_timer}")

    console.log(f"Finding dependencies ... {len(dependencies)}")
    counter = 0
    for d in dependencies:
        counter += 1
        console.log(f"Processing dependency {counter}/{len(dependencies)}")
        console.log(f"repo_id: {d['_repo_id']}")
        console.log(f"{d['Provider']}\n")

        details = memory_kq.get_last_commit_file(d["_repo_id"], d["Provider"])
        repo = memory_kq.get_repo_by_id(d["_repo_id"])
        if repo:
            d["repo_status"] = KospexUtils.development_status(repo["last_seen"])
            d["last_repo_commit"] = repo.get("last_seen", "Unknown")
        else:
            d["repo_status"] = "Unknown"
            d["last_repo_commit"] = "Unknown"
        if details:
            if not d["committer_when"]:
                d["committer_when"] = details["committer_when"]
        if d["committer_when"]:
            d["status"] = KospexUtils.development_status(d["committer_when"])
        else:
            d["status"] = "Unknown"

        dep = {
            "status": d["status"],
            "file_path": d["Provider"],
            "committer_when": d["committer_when"],
            "repos_status": d["repo_status"],
            "last_repo_commit": d["last_repo_commit"],
            "repo_id": d["_repo_id"],
            "tags": d["tech_type"],
        }

        results.append(dep)

    table = Table(title="Dependencies")
    table.add_column("Repo ID", justify="left", style="bright_black", no_wrap=True)
    table.add_column("File Path", style="magenta", justify="left")
    table.add_column("Last Commit", style="bright_black", justify="right")
    table.add_column("Status", style="magenta", justify="right")

    for d in results:
        table.add_row(
            d["repo_id"],
            str(d["file_path"]),
            d.get("committer_when", "Unknown"),
            d["status"],
        )

    console.print(table)

    tech_number = len(dependencies)

    console.log(f"# Dependencies found: {tech_number}")

    if not csv:
        console.log("\nWarning: No results written to CSV", style="red")
        console.log("use -csv to export\n", style="red")

    if csv:
        filename = "dependencies-list.csv"
        console.log(f"Writing dependencies to {filename}")
        KrunnerUtils.write_dict_to_csv(filename, results)


def _resolve_osi_type(wanted):
    """The canonical type label for what the user typed, ignoring case, or None."""
    for label in known_type_labels():
        if label.lower() == wanted.strip().lower():
            return label
    return None


def _osi_export_scope(scope, file_type):
    """The scope part of an OSI export name. A typed run carries its type, or
    `-all -type go.mod` would overwrite the full `-all` export."""
    if not file_type:
        return scope
    return f"{scope}-{re.sub(r'[^A-Za-z0-9]+', '-', file_type).strip('-')}"


def _record_osi_outcomes(outcomes_by_repo, file_type=None):
    """Record what each repository's files produced, so `-next` can see it.

    Without this a full `osi -all` run would leave the queue untouched, and
    `-next` would re-scan the whole estate immediately afterwards. Recording from
    both paths is also what keeps the two consistent: the same manifest produces
    the same record whichever command read it.

    Never allowed to fail the run. The dependency rows are the product; this is
    bookkeeping, and a repository going unrecorded only costs it being scanned
    again sooner than it needed to be.
    """
    from kospex.osi_queue import get_outcome, record_outcome

    for repo_id, outcomes in outcomes_by_repo.items():
        try:
            if file_type:
                # A typed run saw only its own type. Merge into what is on record,
                # dropping the type's earlier entries (a file may be gone), and keep
                # the examined time: the repository was only partly scanned, so
                # `-next` must not read it as current. One never examined gets no
                # record, for the same reason.
                existing = get_outcome(kospex.kospex_db, repo_id)
                if existing is None:
                    continue
                kept = {path: outcome for path, outcome in existing["files"].items()
                        if type_label(path) != file_type}
                record_outcome(kospex.kospex_db, repo_id, {**kept, **outcomes},
                               when=existing["examined_at"])
                continue
            record_outcome(kospex.kospex_db, repo_id, outcomes)
        except Exception as e:                   # noqa: BLE001
            log.warning("could not record the osi outcome for %s: %s", repo_id, e)


def _run_osi_next(limit, request_id, write_csv, max_seconds=None, enrich=True):
    """Run one batched osi pass. Always exits 0 unless something is genuinely wrong.

    Separate from osi() because the exit contract differs. `osi -all` exits 1 on
    "No results", which for a scheduled run would report a failure on every tick
    once the estate is current. Here nothing due is success, and so is a tick that
    finds another run already holding the lock.
    """
    from kospex.osi_next import run_next_batch

    if limit < 1:
        console.log("Error: -next needs a positive number of repositories")
        sys.exit(1)

    if max_seconds is not None and max_seconds < 0:
        console.log("Error: -max-seconds cannot be negative")
        sys.exit(1)

    params = KospexWeb.get_id_params(request_id) if request_id else None

    try:
        result = run_next_batch(
            kospex.kospex_db, limit, request_id=params,
            write_csv=write_csv, max_seconds=max_seconds,
            kospex_query=kospex.kospex_query, echo=console.print, enrich=enrich,
        )
    except ValueError as e:
        # An unhonourable scope, e.g. an author email. Refused rather than
        # silently widened to the whole estate (#158).
        console.log(f"Error: {e}", style="red")
        sys.exit(1)

    if result.skipped:
        return

    if not result.repos:
        console.log("Nothing to scan for this scope.")
        return

    console.log(
        f"Scanned {len(result.repos)} repo(s), {result.packages} package(s) "
        f"in {result.duration_ms}ms  [run {result.run_id}]"
    )
    _echo_staleness_bound(len(result.repos), request_id)


def _plural(n, word):
    """`3 repos`, `1 repo`. Mechanical "(s)" reads badly on a number that is
    unambiguously plural, which "167 repo(s) takes 34 run(s)" was."""
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _echo_staleness_bound(batch_size, request_id):
    """Print how many runs a full pass takes at the rate just achieved.

    A cadence that cannot keep up should be visible from the tool rather than
    inferred from stale data. Expressed in runs, not time, because the interval
    lives in cron and kospex cannot see it.

    `batch_size` is the number of repositories this run actually processed, not the
    requested limit -- a run cut short by -max-seconds did less, and the honest
    projection is from the rate achieved rather than the rate asked for.
    """
    params = KospexWeb.get_id_params(request_id) if request_id else {}
    total = len(kospex.kospex_query.get_repos(**params))
    if not total or not batch_size:
        return
    runs = -(-total // batch_size)      # ceil, no float rounding
    console.log(
        f"At {_plural(batch_size, 'repo')} per run, a full pass over "
        f"{_plural(total, 'repo')} takes {_plural(runs, 'run')} "
        f"-- multiply by your interval for the worst-case staleness."
    )


@cli.command("osi")
@click.option("-all", is_flag=True, default=False, help="Show all opensource packages")
@click.option("-next", "next_", type=click.INT, default=None,
              help="Scan the next N repositories least recently examined. "
                   "Composes with a request_id. For scheduled runs.")
@click.option("-csv", "write_csv", is_flag=True, default=False,
              help="With -next: write one OSI-<repo_id>.csv per repo to the "
                   "assessments directory. Off by default so a scheduled run "
                   "cannot overwrite a full export.")
@click.option("-max-seconds", "max_seconds", type=click.FLOAT, default=None,
              help="With -next: stop STARTING new repositories once this many "
                   "seconds have passed. Bounds a tick when repo cost varies "
                   "(2ms to 109s observed). A repo in flight always finishes, so "
                   "a tick can overshoot by the cost of one repo -- sometimes a "
                   "lot (a 10s budget gave a 109s tick on a 1101-package "
                   "monorepo). The run says so when that happens.")
@click.option("-enrich/-no-enrich", "enrich", default=None,
              help="Look packages up on deps.dev, or only parse and save them. "
                   "Overrides KOSPEX_DEPS_ENRICH (default: enrich).")
@click.option("-type", "file_type", type=click.STRING, default=None,
              help="Scan only one file type, by the label /osi/ shows. Quote the "
                   "label (see the examples above). Not with -next.")
# @click.option('-save', is_flag=True, default=False, help="Save to kospex DB. (Default: False)")
# @click.option('-verbose', is_flag=True, default=False, help="Verbose output. (Default: False)")
@click.argument("request_id", required=False, type=click.STRING)
def osi(all, next_, write_csv, max_seconds, enrich, file_type, request_id):
    """
    Run an opensource inventory process.
    Find all dependency files, extract their names and versions,
    display the results

    A request_id can be GIT_SERVER, GIT_SERVER~ORG, GIT_SERVER~ORG~REPO

    -type scans one file type, by the label the /osi/ summary shows. Quote the
    label: many hold spaces, a * or brackets that the shell acts on. Case is ignored.

    \b
      krunner osi -all -type go.mod
      krunner osi -all -type 'requirements files'
      krunner osi GIT_SERVER~ORG -type '*.csproj'

    With -no-enrich, or KOSPEX_DEPS_ENRICH=false, nothing is looked up: rows
    are saved as not checked, except that rows already looked up at the same
    commit keep that lookup. The run first reports how many current rows in
    its scope were looked up before. -enrich overrides the setting.

    Package names matching KOSPEX_DEPS_PRIVATE (or GOPRIVATE, for Go) are
    never looked up, with or without -enrich; their rows are saved as
    private_skipped. The run first reports the prefixes and warns about any
    current rows in scope that match one and were looked up before.

    """

    try:
        enrich, why_not = KospexDependencies.enrich_decision(enrich)
    except ValueError as e:
        console.log(f"Error: {e}")
        sys.exit(1)
    if not enrich:
        console.log(f"Not looking packages up ({why_not}): parsing and saving only, "
                    "rows are marked not checked. Use -enrich to look them up.")
    # A CA bundle path that doesn't exist fails every lookup with an OSError
    # requests does not wrap: refuse before scanning, not mid-run (#453).
    if enrich and (problem := KospexUtils.ca_bundle_problem()):
        console.log(f"Error: {problem}", style="red")
        sys.exit(1)
    # _report_url_failures() reports this run's failures only: the query
    # object outlives a command.
    kospex.kospex_query.url_failures.clear()

    if next_ is not None and all:
        console.log("Error: -next and -all are mutually exclusive")
        console.log("-all scans everything now; -next scans a slice, for a schedule")
        sys.exit(1)

    if file_type is not None:
        if next_ is not None:
            console.log("Error: -type and -next are mutually exclusive")
            console.log("-next works a queue of whole repositories; -type scans part of one")
            sys.exit(1)
        resolved = _resolve_osi_type(file_type)
        if resolved is None:
            console.log(f"Error: '{file_type}' is not a file type kospex knows")
            console.log("Use a label from the /osi/ summary: " + ", ".join(known_type_labels()))
            sys.exit(1)
        file_type = resolved

    if next_ is not None:
        if not enrich:
            _report_earlier_lookups(kospex.kospex_query, request_id)
        _report_private_lookups(kospex.kospex_query, request_id)
        # Batched path: its own exit contract. Nothing due and a busy lock are
        # both success, because a scheduler must not see a failure for either.
        _run_osi_next(next_, request_id, write_csv, max_seconds, enrich=enrich)
        _report_url_failures(kospex.kospex_query)
        return

    if write_csv:
        console.log("Error: -csv applies to -next only")
        console.log("-all and a bare request_id already write their CSV exports")
        sys.exit(1)

    if max_seconds is not None:
        console.log("Error: -max-seconds applies to -next only")
        sys.exit(1)

    if all and request_id:
        console.log("Error: -all and request_id are mutually exclusive")
        sys.exit(1)
    elif not all and not request_id:
        console.log("Please use -all or provide request_id")
        console.log(
            "The request_id format should be GIT_SERVER, GIT_SERVER~ORG, GIT_SERVER~ORG~REPO"
        )
        sys.exit(1)

    # Before we load all the data, let's check if the request_id is valid
    repos = KospexQuery().get_repos(request_id=request_id)

    # Check if the request_id is valid
    if not repos:
        console.log(f"No results found for: '{request_id}', have you sync'ed repositories for this scope?")
        sys.exit(1)

    # Queried straight off disk. This used to copy commit_files, file_metadata,
    # repos and url_cache into an in-memory database first — and it ran BEFORE
    # the scoping below, so `krunner osi <repo_id>` paid a whole-estate copy to
    # look at one repo. Only file_metadata and repos were ever read from it;
    # commit_files and url_cache got zero statements, and url_cache could not be
    # used in any case because KospexDependencies below is built on the on-disk
    # handle, so the deps.dev cache lives there regardless.
    #
    # The copy also carried no indexes — create_memory_kospex_query builds its
    # tables with CREATE TABLE AS SELECT, which does not reproduce the primary
    # key — so each per-repo lookup was a full scan of RAM rather than of disk.
    # It was never a substitute for an index.
    params = {}
    if request_id:
        params = KospexWeb.get_id_params(request_id)
    repos = kospex.kospex_query.get_repos(**params)
    results = []

    if not enrich:
        _report_earlier_lookups(kospex.kospex_query, request_id)
    _report_private_lookups(kospex.kospex_query, request_id)

    kdeps = KospexDependencies(kospex_db=kospex.kospex_db, kospex_query=kospex.kospex_query)

    # One extraction loop, shared with `-next`. This used to be an inline copy
    # that swallowed parse failures with `except (JSONDecodeError, OSError):
    # continue`, so the same manifest produced a different record depending on
    # which command read it — exactly the drift the registry dispatch was
    # introduced to stop, recreated one level up. extract_repo() reports a
    # parse_error against the file instead of discarding it, and its except is
    # broad, so a TOMLDecodeError marks one file rather than ending the run.
    outcomes_by_repo = {}

    for r in repos:
        console.log(f"Running OSI on {r['_repo_id']} ...\n")
        reqs, outcomes = extract_repo(
            r["_repo_id"], kospex.kospex_query, kdeps, echo=console.print,
            file_type=file_type)
        outcomes_by_repo[r["_repo_id"]] = outcomes
        results.extend(reqs)
        for provider, outcome in sorted(outcomes.items()):
            console.print(f"  {provider}: {outcome}")

    enrich_dependency_records(
        results, kdeps, echo=console.print,
        progress=lambda m: log.info("osi: %s", m), enrich=enrich)
    _report_url_failures(kospex.kospex_query)

    # Recorded before the no-results exit below, because "examined and found
    # nothing" is exactly the fact worth keeping -- an estate with no parseable
    # dependencies would otherwise leave no trace of having been scanned, and
    # `-next` would queue every repository again.
    _record_osi_outcomes(outcomes_by_repo, file_type=file_type)

    if not results or len(results) == 0:
        console.print("No results", style="red")
        sys.exit(1)

    # Persist the enriched dependency data so the /dependencies/ web view and
    # repeat scans have current advisory data (not just the CSV exports below).
    written = kdeps.save_dependencies(results, source="krunner osi")
    console.log(f"Wrote {written} dependency rows to the kospex DB")

    # Determine scope based on -all flag or request_id
    if all:
        scope = "all"
    else:
        scope = request_id

    scope = _osi_export_scope(scope, file_type)

    # Generate filename using assessment type
    filename = AssessmentTypes.generate_filename(AssessmentTypes.OSI, scope)

    # Write to current directory
    console.log(f"Writing dependencies to {filename}")
    KrunnerUtils.write_dict_to_csv(filename, results)

    # Write to assessments directory
    AssessmentTypes.ensure_assessments_dir()
    assessments_path = AssessmentTypes.get_assessments_path(AssessmentTypes.OSI, scope)
    console.log(f"Writing dependencies to {assessments_path}")
    KrunnerUtils.write_dict_to_csv(str(assessments_path), results)


def _report_earlier_lookups(kospex_query, request_id):
    """Before a run with lookups off, say whether the scope already holds
    looked-up rows. On a machine set up with lookups off from the start this
    should always be none; anything else means lookups ran here at some point.
    Those rows keep their data while their commit is unchanged."""
    try:
        params = KospexWeb.get_id_params(request_id) if request_id else None
        summary = kospex_query.looked_up_dependencies(params)
    except ValueError:
        return  # An unusable scope; the run itself reports it.
    except sqlite3.Error as e:
        # e.g. a DB behind the migration that added last_checked. The report
        # is advice; it must not stop the run.
        console.log(f"Could not check for earlier lookups: {e}")
        return
    if not summary["rows"]:
        console.log("No current dependency rows in this scope have been looked up.")
        return
    console.log(f"Warning: {summary['rows']} current dependency rows in this scope "
                f"were looked up before (most recently {summary['last_checked']} UTC). "
                "Rows for an unchanged commit keep that lookup; rows for new commits "
                "are saved not checked.", style="yellow")


def _report_url_failures(kospex_query):
    """After lookups, say why rows are lookup_error when requests got no
    response at all -- every lookup failing TLS verification behind a proxy
    otherwise looked like an ordinary run (#453)."""
    failures = getattr(kospex_query, "url_failures", None)
    for line in KospexUtils.url_failure_summary(failures):
        console.print(line, style="yellow", markup=False)
    # In krunner.log too: a scheduled run's output usually goes nowhere.
    if line := KospexUtils.url_failure_log_line(failures):
        log.warning("osi: %s", line)


def _report_private_lookups(kospex_query, request_id):
    """Before a run, when private prefixes are set, say what they are and
    whether any current row in scope that matches one was looked up before:
    those names have already been sent. On a machine set up with the prefixes
    from the start this should always be none."""
    private = HabitatConfig.get_instance().deps_private
    if not private:
        return
    console.log(f"Private packages: {private.summary()}")
    try:
        params = KospexWeb.get_id_params(request_id) if request_id else None
        looked_up = kospex_query.looked_up_dependency_names(params)
    except ValueError:
        return  # An unusable scope; the run itself reports it.
    except sqlite3.Error as e:
        console.log(f"Could not check private packages for earlier lookups: {e}")
        return
    matched = [r for r in looked_up if private.match(r["package_type"], r["package_name"])]
    if not matched:
        console.log("No current rows matching a private prefix have been looked up.")
        return
    rows = sum(r["rows"] for r in matched)
    latest = max(r["last_checked"] for r in matched)
    console.log(f"Warning: {rows} current dependency rows in this scope match a private "
                f"prefix and were looked up before (most recently {latest} UTC).",
                style="yellow")


@cli.command("devs-by-tag")
@click.option("-csv", is_flag=True, default=False, help="Save to CSV file. (Default: False)")
@click.option("-tag", required=False, type=click.STRING)
@click.option("-filename", required=False, type=click.STRING)
def devs_by_tag(csv, tag, filename):
    """
    Find all files (last modified only) which have the tag,
    and the developers that have modified them.
    use -csv to write the results to the csv file dependencies-list.csv
    """
    files = []
    results = []
    # This will be the memory kospex query object
    memory_kq = None

    if not tag and not filename:
        console.log("\nWarning: One of tag or filename are required", style="red")
        exit(1)

    console.log("Loading data to in memory database ...")
    with KospexTimer("Loading data to in memory database") as load_memory:
        memory_kq = kospex.kospex_query.create_memory_kospex_query(
            ["commits", "commit_files", "file_metadata"]
        )
    console.log(f"Loaded tables to memory db {load_memory}")

    console.log("Creating indexes ...")
    with KospexTimer("creating indexes") as index_timer:
        memory_kq.kospex_db["commits"].create_index(["hash"])
        memory_kq.kospex_db["commit_files"].create_index(["hash", "committer_when"])
        # memory_kq.kospex_db["commit_files"].create_index(['committer_when'])
    console.log(f"{index_timer}")

    with KospexTimer("Grabbing all files with the tag {tag} from memory DB") as memory_timer:
        print(f"tag: {tag}, filename: {filename}")
        # results = memory_kq.get_developers_by_tag(tag=tag,filename=filename)
        files = memory_kq.get_metadata_files(tag=tag, filename=filename)
    console.log(f"{memory_timer}")

    console.log(f"Processing files ... {len(files)}")
    counter = 0
    for item in files:
        counter += 1
        console.log(f"Processing file {counter}/{len(files)}")
        console.log(f"repo_id: {item['_repo_id']}")
        console.log(f"{item['Provider']}\n")
        authors = memory_kq.get_file_authors(file_name=item["Provider"], repo_id=item["_repo_id"])
        for author in authors:
            results.append(author)
        # console.log(item)
        # console.log(authors)

    table = Table(title="Authors")
    table.add_column("Author", style="bright_black", justify="left")
    table.add_column("File Path", style="magenta", justify="left")
    table.add_column("Last Commit", style="bright_black", justify="right")
    table.add_column("Commits", style="blue", justify="right")
    table.add_column("Repo ID", justify="left", style="bright_black", no_wrap=True)

    for d in results:
        table.add_row(
            d["author_email"],
            str(d["file_path"]),
            d.get("committer_when", "Unknown"),
            str(d["commits"]),
            d["_repo_id"],
        )

    console.print(table)

    tech_number = len(results)

    console.log(f"# authors and files found: {tech_number}")

    if not csv:
        console.log("\nWarning: No results written to CSV", style="red")
        console.log("use -csv to export\n", style="red")

    if csv:
        filename = "devs-by-tag.csv"
        console.log(f"Writing dependencies to {filename}")
        KrunnerUtils.write_dict_to_csv(filename, results)


@cli.command("tenure")
@click.option(
    "-days",
    is_flag=False,
    default=90,
    help="Days since last commit = Left (Default: 90)",
)
@click.option("-seen", is_flag=False, default=365, help="Seen in the last X days (Default: 365)")
@click.option("-csv", is_flag=True, default=False, help="Save to CSV file. (Default: False)")
def tenure(days, seen, csv):
    """
    Show the tenure of developers
    """

    results = []

    # This will be the memory kospex query object
    memory_kq = None

    console.log("Loading data to in memory database ...")
    with KospexTimer("Loading data to in memory database") as load_memory:
        memory_kq = kospex.kospex_query.create_memory_kospex_query(["commits"])
    console.log(f"Loaded tables to memory db {load_memory}")

    console.log("Creating indexes ...")
    with KospexTimer("creating indexes") as index_timer:
        memory_kq.kospex_db["commits"].create_index(["committer_when"])
    console.log(f"{index_timer}")

    console.log("Creating indexes ...")
    with KospexTimer("Calculating tenure") as memory_timer:
        results = memory_kq.authors()
    console.log(f"{memory_timer}")

    # email, first_commit, last_commit, years_active, repos

    table = Table(title="Authors")
    table.add_column("Developer", style="bright_black", justify="left")
    table.add_column("First Commit", style="magenta", justify="left")
    table.add_column("Last Commit", style="bright_black", justify="right")
    table.add_column("Years Active", style="blue", justify="right")
    table.add_column("# Repos", justify="right", style="bright_black")
    table.add_column("# Commits", justify="right", style="bright_black")

    tenure_groups = {
        "< 1 year": 0,
        "1-2 years": 0,
        "2-3 years": 0,
        "3-4 years": 0,
        "4-5 years": 0,
        "5+ years": 0,
    }

    leavers = 0

    developer_leavers = []

    for dev in results:
        # If last_seen > days they've left
        # and we've seen them in the seen timeframe (default we've seen them in the last year)
        #
        if dev["last_seen"] > days and seen > dev["last_seen"]:
            leavers += 1
            days_active = KospexUtils.days_between_datetimes(
                dev["first_commit"], dev["last_commit"]
            )
            years_active = round(days_active / 365, 3)
            dev["years_active"] = years_active

            if years_active < 1:
                tenure_groups["< 1 year"] += 1
            elif years_active < 2:
                tenure_groups["1-2 years"] += 1
            elif years_active < 3:
                tenure_groups["2-3 years"] += 1
            elif years_active < 4:
                tenure_groups["3-4 years"] += 1
            elif years_active < 5:
                tenure_groups["4-5 years"] += 1
            else:
                tenure_groups["5+ years"] += 1

            table.add_row(
                dev["author_email"],
                dev["first_commit"],
                dev["last_commit"],
                str(years_active),
                str(dev["repos"]),
                str(dev["commits"]),
            )

            developer_leavers.append(dev)

    console.print(table)

    tenure_percentages = KospexUtils.convert_to_percentage(tenure_groups)

    stat_table = Table(title="Tenure of Leavers Summary")
    stat_table.add_column("Tenure", style="bright_black", justify="left")
    stat_table.add_column("Number", style="bright_black", justify="right")
    stat_table.add_column("Percentage", style="bright_black", justify="right")
    for k in tenure_percentages.keys():
        stat_table.add_row(k, str(tenure_groups[k]), str(tenure_percentages[k]) + "%")

    console.print()
    console.print(stat_table)
    console.print(f"\nTotal number of developers seen: {len(results)}")
    console.print(f"Number of Leavers: {leavers}\n")

    if not csv:
        console.print("\nWarning: No results written to CSV", style="red")
        console.print("use -csv to export\n", style="red")

    if csv:
        filename = "developer-tenure-leavers.csv"
        console.log(f"Writing dependencies to {filename}")
        KrunnerUtils.write_dict_to_csv(filename, developer_leavers)


@cli.command("find-docker")
@click.option("-out", type=click.STRING, help="filename to write CSV results to.")
@click.option("-images", is_flag=True, default=False, help="Extract image names")
@click.argument("directory", required=False, type=click.Path(exists=True))
def find_docker(directory, out, images):
    """
    Find docker related files in the given directory.
    """
    if not directory:
        directory = "."  # default to current directory

    print("\nSearch directory: " + os.path.abspath(directory))

    print("\nDockerfiles and docker-compose* files found ...\n")

    dirs = KospexUtils.find_repos(directory)
    repo_data = KospexUtils.get_all_last_commit_info(dirs)
    # only access repo key if repo key is present
    repos = [data.get("repo") for data in repo_data if "repo" in data]
    unique_repos = list(set(repos))
    stats_dict = {key: KospexUtils.init_repo_stats() for key in unique_repos}

    repo_status = {data.get("repo"): data.get("status") for data in repo_data if "status" in data}

    files = KrunnerUtils.find_dockerfiles_in_repos(dirs)
    records = KospexUtils.get_git_metadata(files)

    for r in records:
        repo = r.get("repo")
        if repo:
            stats_dict[repo] = KospexUtils.add_status(stats_dict[repo], r.get("status"))
            r["repo_status"] = repo_status.get(repo)

    if images:
        records = KrunnerUtils.get_docker_images(records)
        images_list = []
        for r in records:
            img = r.get("base_image")
            images_list.append(KospexUtils.parse_docker_image(img))
        registries = KrunnerUtils.count_dict_keyvalues(images_list, "registry")

    table = KospexUtils.get_dependency_files_table(records, images=images)
    print(table)

    if out:
        KospexUtils.list_dict_2_csv(records, out)

    print("\nMaintenance stats for Docker file types\n")
    status_table = KospexUtils.get_repo_stats_table(stats=stats_dict)
    print(status_table)

    if images:
        print("\n# of Docker images by registry")
        print(registries)
        print(KospexUtils.get_keyvalue_table(registries))
        print()


@cli.command("find-actions")
@click.option(
    "-repo",
    "repo_id",
    type=click.STRING,
    default=None,
    help="Filter to a specific repo (format: server~org~repo)",
)
def find_actions(repo_id):
    """
    Find all GitHub Actions referenced in workflow files across repos.

    Queries kospex metadata for files panopticas tagged as "workflow",
    parses each YAML, and extracts every `uses:` reference (step actions
    and job-level reusable workflows). Results are displayed as a table
    and written to CSV in the current directory and the assessments
    directory.

    Without -repo, scopes to all repos in the database.
    """
    kq = KospexQuery()

    repo_paths = kq.get_repo_file_paths(repo_id=repo_id)
    if not repo_paths:
        if repo_id:
            console.log(
                f"No local file_path for repo '{repo_id}' "
                f"(or repo not found in the database).",
                style="red",
            )
        else:
            console.log("No repos with local file paths in the database.", style="red")
        sys.exit(1)

    console.log(f"Found {len(repo_paths)} repo(s) with local paths")

    workflow_files = kq.get_metadata_files(tag="workflow", repo_id=repo_id)
    console.log(f"Found {len(workflow_files)} workflow file(s) in metadata")

    if not workflow_files:
        console.log("No workflow files found.", style="yellow")
        return

    records = []
    skipped = 0

    for wf in workflow_files:
        wf_repo_id = wf["_repo_id"]
        provider = wf["Provider"]
        repo_path = repo_paths.get(wf_repo_id)
        if not repo_path:
            skipped += 1
            continue

        full_path = os.path.join(repo_path, provider)
        actions = extract_workflow_actions(full_path)

        for action in actions:
            records.append({
                "_repo_id": wf_repo_id,
                "Provider": provider,
                "action": action["action"],
                "action_owner": action["action_owner"],
                "action_name": action["action_name"],
                "pinned_version": action["pinned_version"],
                "pin_type": action["pin_type"],
                "github_action": action["github_action"],
            })

    if skipped:
        console.log(
            f"Skipped {skipped} workflow file(s) — repo not found locally", style="yellow"
        )

    table = Table(title="GitHub Actions Found", show_lines=False)
    table.add_column("Repo ID", style="bright_black", no_wrap=True, max_width=40)
    table.add_column("Workflow File", style="magenta", no_wrap=True)
    table.add_column("Action", style="cyan", no_wrap=True)

    for r in records:
        table.add_row(r["_repo_id"], r["Provider"], r["action"])

    console.print(table)
    console.print(f"\nTotal actions found: {len(records)}")

    if not records:
        return

    scope = repo_id if repo_id else "all"

    filename = AssessmentTypes.generate_filename(AssessmentTypes.GH_ACTIONS, scope)
    console.log(f"Writing actions to {filename}")
    KrunnerUtils.write_dict_to_csv(filename, records)

    AssessmentTypes.ensure_assessments_dir()
    assessments_path = AssessmentTypes.get_assessments_path(AssessmentTypes.GH_ACTIONS, scope)
    console.log(f"Writing actions to {assessments_path}")
    KrunnerUtils.write_dict_to_csv(str(assessments_path), records)


@cli.command("find-repos")
@click.argument("directory", required=False, type=click.Path(exists=True))
def find_repos(directory):
    """
    Find all git repositories found in the given directory.
    If no directory is passed, the current directory is used.
    """
    if not directory:
        # directory = os.getcwd()
        directory = "."  # default to current directory

    print("\nDirectory: " + os.path.abspath(directory))
    kospex.list_repos(directory)


def _run_scanner(argv, cwd, stdout_path=None):
    """Run a scanner tool via subprocess — never a shell.

    argv: the command as a list (no shell string, no interpolation).
    cwd:  directory the tool runs in, so it scans the intended repo.
    stdout_path: if given, the child's stdout is written to this file
        (trufflehog's -j JSON output); otherwise the tool writes its own file.
    Returns the CompletedProcess, or None if the tool is not installed.
    """
    try:
        if stdout_path is not None:
            with open(stdout_path, "wb") as out:
                return subprocess.run(argv, cwd=cwd, stdout=out, check=False)
        return subprocess.run(argv, cwd=cwd, check=False)
    except FileNotFoundError:
        # Only a missing executable is skip-and-continue. A bad cwd or output
        # directory also raises FileNotFoundError but is a real error — if the
        # tool itself exists on PATH, re-raise rather than mislabel it.
        if shutil.which(argv[0]) is not None:
            raise
        # Tool not on PATH. Don't abort the whole run, and don't leave a
        # 0-byte report behind — an empty file would trip the caller's
        # "skip, file exists" guard on the next run and silently mask the repo.
        if stdout_path is not None and os.path.exists(stdout_path):
            os.remove(stdout_path)
        print(f"ERROR: scanner not found on PATH: {argv[0]}")
        return None


@cli.command("trufflehog")
@click.option(
    "--only-verified",
    is_flag=True,
    default=False,
    help="use --only-verified. (Default: False)",
)
@click.argument("directory", type=click.Path(exists=True))
def trufflehog_scan(only_verified, directory):
    """Run trufflehog on all git repositories found in the given directory."""
    print("\nDirectory: " + os.path.abspath(directory))
    dirs = KospexUtils.find_repos(directory)
    for d in dirs:
        print("\nRepo: " + d)
        kospex.set_repo_dir(d)
        try:
            fname = kospex.generate_krunner_filename(function="TRUFFLEHOG", ext="json")
        except ValueError as e:
            print(f"Skipping {d}: {e}")
            continue
        if not os.path.exists(fname):
            argv = ["trufflehog", "filesystem", "-j"]
            if only_verified:
                argv.append("--only-verified")
            argv.append(".")
            print(f"{' '.join(argv)}  (cwd={d}, output={fname})")
            _run_scanner(argv, cwd=d, stdout_path=fname)
        else:
            print(f"Skipping, file {fname} exists")


@cli.command("grep")
@click.option("-keyword", type=click.STRING, required=True, help="String to search for.")
@click.argument("directory", type=click.Path(exists=True))
def grep(keyword, directory):
    """Run a 'grep' on all git repositories found in the given directory."""
    print("\nDirectory: " + os.path.abspath(directory))
    dirs = KospexUtils.find_repos(directory)
    print("# repos: " + str(len(dirs)))
    for d in dirs:
        print("\nRepo: " + d)
        _run_scanner(["grep", "-Rn", "-e", keyword, "."], cwd=d)


@cli.command("todo")
@click.option("-save", is_flag=True, default=False, help="Save to kospex DB. (Default: False)")
@click.argument("directory", type=click.Path(exists=True))
def todo(save, directory):
    """Search for the keyword TODO in files in git repos.

    Write the results to the observations table with -save
    """
    print("\nDirectory: " + os.path.abspath(directory))
    dirs = KospexUtils.find_repos(directory)
    print("# repos: " + str(len(dirs)))
    for d in dirs:
        print("\nRepo: " + d)
        # set_repo() reads the git metadata with 'git -C', unlike set_repo_dir()
        # which chdirs the whole process into the repo.
        kgit = KospexGit()
        kgit.set_repo(d)
        details = kgit.add_git_to_dict({})
        details["hash"] = kgit.current_hash
        details["observation_key"] = "GREP_TODO"
        details["observation_type"] = "FILE"
        # _repo_id,hash,file_path,observation_key
        # Explicit pattern and search path, and run it in the repo with cwd=.
        # The old "TODO *" only matched a bare TODO by accident (in a BRE, '*'
        # means zero-or-more of the preceding space), and the missing path
        # operand relied on grep defaulting to '.' under -R. Excluding .git
        # keeps git's own shipped hook samples, which contain TODOs, out of the
        # observations.
        #
        # grep prints the matching lines of file content, which needn't be
        # UTF-8 (#478). LC_ALL=C makes every byte text, so GNU grep doesn't
        # call a Latin-1 file binary and silently drop its TODOs under a UTF-8
        # locale; only files with NUL bytes stay binary, as with macOS grep.
        # SUBPROCESS_TEXT then decodes those bytes without raising.
        cmd = ["grep", "-Rn", "--exclude-dir=.git", "TODO", "."]
        result = subprocess.run(
            cmd, cwd=d, capture_output=True, env={**os.environ, "LC_ALL": "C"},
            **KospexUtils.SUBPROCESS_TEXT,
        ).stdout.split("\n")
        for raw in result:
            obs = details.copy()
            # print(i)
            params = KrunnerUtils.extract_grep_parameters(raw)
            # We may get a None here for warnings like binary files
            if params:
                filename, line, finding = params
                # print(filename)
                obs["file_path"] = filename
                obs["line_number"] = line
                obs["data"] = finding
                obs["raw"] = raw
                print(obs)
                if save:
                    kospex.kospex_query.add_observation(obs)


@cli.command("git-pull")
@click.option("-sync", is_flag=True, default=True, help="Sync to kospex DB. (Default: True)")
@click.argument("directory", required=False, type=click.Path(exists=True))
def git_pull(directory, sync):
    """Run a 'git pull' on all git repositories found in the given directory."""
    if not directory:
        # directory = os.getcwd()
        directory = "."  # default to current directory
    print("\nDirectory: " + os.path.abspath(directory))

    dirs = KospexUtils.find_repos(directory)
    print("# repos: " + str(len(dirs)))
    errors = KrunnerUtils.RunErrors(logger=log, console=console)
    for d in dirs:
        print("\nRepo: " + d)
        # A list with no shell, run in the repo rather than chdir'ing the process
        # around it. Fast-forward only: a clone whose remote history was rewritten
        # is left as it was and not synced, rather than rebased or merged.
        argv, _ = KospexGit.pull_command(d)
        if subprocess.run(argv, check=False).returncode != 0:
            errors.add(KrunnerUtils.GIT_ERROR, d,
                       "git pull --ff-only failed; clone left as it was, not synced")
            continue
        if sync:
            print("Syncing to kospex DB ...")
            try:
                kospex.sync_repo(d)
            except RepoPathConflict as exc:
                # Already synced from another clone that still exists — skip it
                # rather than repointing the repos row mid-walk.
                errors.add(KrunnerUtils.PATH_CONFLICT, exc.repo_id, str(exc))

    if error_summary := errors.summary_table():
        console.print(error_summary)


@cli.command("gitleaks")
@click.argument("directory", type=click.Path(exists=True))
def gitleaks_scan(directory):
    """Run a 'gitleaks detect' on all git repositories found in the given directory."""
    print("\nDirectory: " + os.path.abspath(directory))
    dirs = KospexUtils.find_repos(directory)
    print(f"About to run gitleaks on {len(dirs)} repos\nThis may take a while ...")
    for d in dirs:
        print("\nRepo: " + d)
        kospex.set_repo_dir(d)
        try:
            fname = kospex.generate_krunner_filename(function="GITLEAKS", ext="json")
        except ValueError as e:
            print(f"Skipping {d}: {e}")
            continue
        if not os.path.exists(fname):
            _run_scanner(["gitleaks", "detect", "-r", fname], cwd=d)
        else:
            print(f"Skipping, file {fname} exists")
        print("\n")


@cli.command("secrets-hotspots")
@click.option("-git_server", type=click.STRING, help="Git server to limit results to.")
@click.option("-org_key", type=click.STRING, help="Org key [server~org] to limit results to.")
def secrets_hotspots(git_server, org_key):
    """Identify secrets hotspots from tools that have been run."""

    user_kospex_home = os.path.expanduser("~/kospex")
    heatmap = {}
    print(user_kospex_home)
    krunner_path = f"{user_kospex_home}/krunner"

    globber = f"{user_kospex_home}/krunner/*GITLEAKS*.json"
    print(globber)
    results = glob.glob(globber)
    for r in results:
        if details := kospex.extract_krunner_file_details(r, krunner_home=krunner_path):
            if details["repo_id"] not in heatmap:
                heatmap[details["repo_id"]] = {}

            gitleaks = KrunnerUtils.load_gitleaks(r)

            if gitleaks:
                heatmap[details["repo_id"]]["gitleaks"] = len(gitleaks)
            else:
                heatmap[details["repo_id"]]["gitleaks"] = 0

    trufflehog_globber = f"{user_kospex_home}/krunner/*TRUFFLEHOG*.json"
    results = glob.glob(trufflehog_globber)
    for r in results:
        if details := kospex.extract_krunner_file_details(r, krunner_home=krunner_path):
            if details["repo_id"] not in heatmap:
                print("New repo_id in heatmap")
                heatmap[details["repo_id"]] = {}
            trufflehog = KrunnerUtils.load_trufflehog(r)
            if trufflehog:
                heatmap[details["repo_id"]]["trufflehog"] = len(trufflehog)
            else:
                heatmap[details["repo_id"]]["trufflehog"] = 0

    print(heatmap)
    table = KrunnerUtils.get_secrets_heatmap_table(heatmap)
    print(table)


@cli.command("semgrep")
@click.argument("directory", type=click.Path(exists=True))
def semgrep(directory):
    """
    Run a 'semgrep scan' on all git repositories found in the given directory.
    """
    print("\nDirectory: " + os.path.abspath(directory))
    dirs = KospexUtils.find_repos(directory)
    print("# repos: " + str(len(dirs)))
    for d in dirs:
        print("\nRepo: " + d)
        kospex.set_repo_dir(d)
        try:
            fname = kospex.generate_krunner_filename(function="SEMGREP", ext="json")
        except ValueError as e:
            print(f"Skipping {d}: {e}")
            continue
        if not os.path.exists(fname):
            _run_scanner(["semgrep", "scan", "--json", "-o", fname], cwd=d)
        else:
            print(f"Skipping, file {fname} exists")


@cli.command("find-urls")
def find_urls():
    """Find all URLs in files in the current directory"""
    # Define the URL pattern for grep
    # This is a basic URL pattern to capture http, https and ftp

    url_pattern = "(ftp|https?)://[a-zA-Z0-9.-]+(:[0-9]+)?(/[a-zA-Z0-9._/?&=-]*)?"

    # Construct the grep command
    # -r for recursive, -E for extended regular expressions,
    # and -o to only output the matching part of the file
    # -n for the line number
    # grep_command = ['grep', '-rEon', url_pattern, "*"]

    grep_command = f"grep -rEon {url_pattern}"
    urls = None
    try:
        urls = subprocess.check_output(shlex.split(grep_command), encoding="utf-8")
    except subprocess.CalledProcessError as e:
        print(e.stderr)
        print(f"Error executing grep: {e}", file=sys.stderr)

    lines = urls.split("\n")
    for l in lines:
        parts = KrunnerUtils.extract_grep_parameters(l)
        if parts:
            l.strip()
            filename, line_num, url = parts
            print(filename + " " + line_num + " " + url)


@cli.command("find-js-src")
def find_js_src():
    """Find javascript refs in HTML files in the current directory"""
    # Define the URL pattern for grep
    # This is a basic URL pattern to capture http, https and ftp
    # directory = os.getcwd()
    directory = "."
    print("\nDirectory: " + os.path.abspath(directory))

    for root, _, files in os.walk(directory):
        for file in files:
            if file.endswith(".html") or file.endswith(".htm"):
                KrunnerUtils.find_js_libraries(os.path.join(root, file))


if __name__ == "__main__":
    cli()
