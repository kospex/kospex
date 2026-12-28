"""The files of one dependency file type, for /osi/?type=: filter, sort and page.

Pure: it works on the file rows /osi/ has already read and annotated, so the
counts above the list never change with the filter.
"""
import os
from urllib.parse import quote, urlencode

from kospex.dependencies.file_types import type_label
from kospex.package_summary import page_of

FILE_SORTS = ("repo", "file", "last_commit", "status", "days_ago", "extracted")
DEFAULT_SORT = "days_ago"
# Fresher first, as the status column reads left to right in the summary.
_STATUS_RANK = {"Active": 0, "Aging": 1, "Stale": 2, "Unmaintained": 3}
CSV_FIELDS = ["repo", "file", "last_commit", "status", "days_ago", "extracted"]


def files_of(files, label=None, filename=None, text=None):
    """Files of one type (`label`, as the summary shows it), of one file name
    (the exact base name), whose repository or path contains `text`, ignoring case."""
    needle = (text or "").strip().lower()
    kept = []
    for f in files:
        provider = f.get("Provider") or ""
        if label and type_label(provider) != label:
            continue
        if filename and os.path.basename(provider) != filename:
            continue
        if needle and needle not in provider.lower() and needle not in (f.get("_git_repo") or "").lower():
            continue
        kept.append(f)
    return kept


def _sort_key(sort):
    if sort == "repo":
        return lambda f: ((f.get("_git_repo") or "").lower(), f.get("Provider") or "")
    if sort == "file":
        return lambda f: ((f.get("Provider") or "").lower(), (f.get("_git_repo") or "").lower())
    if sort == "last_commit":
        return lambda f: str(f.get("committer_when") or "")
    if sort == "status":
        return lambda f: _STATUS_RANK.get(f.get("status"), len(_STATUS_RANK))
    if sort == "extracted":
        return lambda f: bool(f.get("extracted"))
    return lambda f: f.get("days_ago") if f.get("days_ago") is not None else float("inf")


def default_order(sort):
    """Direction a column sorts in when none is asked for: names, status and days
    ago run smallest first (days ago has always read that way), the rest newest first."""
    return "asc" if sort in ("repo", "file", "days_ago", "status") else "desc"


def sorted_files(files, sort=DEFAULT_SORT, order=None):
    if sort not in FILE_SORTS:
        raise ValueError(f"sort must be one of {', '.join(FILE_SORTS)}")
    if order not in (None, "", "asc", "desc"):
        raise ValueError("order must be asc or desc")
    return sorted(files, key=_sort_key(sort), reverse=(order or default_order(sort)) == "desc")


def csv_rows(files):
    """One row per file for the CSV, in the page's own columns."""
    return [{"repo": f.get("_git_repo"), "file": f.get("Provider"),
             "last_commit": f.get("committer_when"), "status": f.get("status"),
             "days_ago": f.get("days_ago"), "extracted": "yes" if f.get("extracted") else "no"}
            for f in files]


def osi_files_url(scope_id, **options):
    """/osi/ for a scope, with the file list options. Empty options are dropped."""
    path = "/osi/" + (quote(scope_id, safe="~") if scope_id else "")
    query = {key: value for key, value in options.items() if value}
    return f"{path}?{urlencode(query)}" if query else path


__all__ = ["FILE_SORTS", "files_of", "sorted_files", "csv_rows", "osi_files_url",
           "default_order", "page_of", "CSV_FIELDS", "DEFAULT_SORT"]
