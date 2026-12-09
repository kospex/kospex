"""Counting rules shared by the package pages.

Pure: it works on dependency_data and file_metadata rows already read from the
database. Design: changes/202612-package-summary-pages.md ("Counting rules").
"""
import re
from urllib.parse import quote, urlencode

from kospex.dependencies.file_types import NOT_A_SOURCE_KINDS
from kospex.extractors.constraints import classify_constraint
from kospex.extractors.npmlock import npm_alias_target
from kospex.extractors.registry import classify

# Registry entry names.
LOCKFILE_TYPES = {"pnpm-lock", "npm-lock", "npm-shrinkwrap", "uv-lock", "yarn-lock",
                  "gradle-lockfile"}
# Lockfiles that don't say which dependencies are direct: every row is saved as
# transitive.
USE_NOT_STATED_TYPES = {"yarn-lock", "gradle-lockfile"}

_FIRST_PARTY_KINDS = ("workspace", "link")
_RANGE_KINDS = ("caret", "tilde", "gte", "bounded", "excluded")
# The number after an operator that does not name an allowed minimum (`<`, `<=`,
# `!=`, `>`), and after one that does.
_BOUND_OPERAND = re.compile(r"(?:<=|<|!=|>(?!=))\s*v?(\d[\w.+*-]*)")
_FLOOR_OPERAND = re.compile(r"(?:>=|==|~=|\^|~(?!=))\s*v?(\d[\w.+*-]*)")


def normalise_name(ecosystem, name):
    """The form two spellings of one package share."""
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", name or "").lower()  # PEP 503
    if ecosystem == "nuget":
        return (name or "").lower()
    return name or ""


def _alias_target(row):
    if row.get("version_kind") != "alias":
        return None
    return npm_alias_target(row.get("package_version"))


def row_package_name(row):
    """The package a row is a use of: for an npm alias, its target."""
    target = _alias_target(row)
    return target[0] if target else row.get("package_name")


def is_first_party(row):
    return row.get("version_kind") in _FIRST_PARTY_KINDS


def _declared_version(row):
    target = _alias_target(row)
    return target[1] if target else row.get("package_version")


def _is_only_a_bound(row, version):
    """True when version is a number the declaration writes as a ceiling or an
    exclusion: `<7` was recorded as 7, the one version it cannot be. A lookup
    that evaluated the range records a version the range allows instead."""
    declared = _declared_version(row) or ""
    return (version in _BOUND_OPERAND.findall(declared)
            and version not in _FLOOR_OPERAND.findall(declared))


def version_key(row):
    """The version a row counts under, or None when it names no single version.
    Range operators are removed, so `^3.7.7` and `3.7.7` are one version."""
    # Imported here: kospex_dependencies pulls in git and HTTP code.
    from kospex_dependencies import KospexDependencies

    if is_first_party(row):
        return None
    resolved = row.get("resolved_version")
    if row.get("version_kind") == "commit":
        return resolved or row.get("package_version") or None

    dependencies = KospexDependencies()
    ecosystem = row.get("package_type")
    if not resolved:  # saved with lookups off
        declared = _declared_version(row)
        if not declared:
            return None
        resolved = dependencies.clean_version_spec(declared, ecosystem)
    if not dependencies.is_concrete_version(resolved, ecosystem):
        return None
    return None if _is_only_a_bound(row, resolved) else resolved


def _file_type(row):
    extractor = classify(row.get("file_path") or "").extractor
    return extractor.name if extractor else None


def use_state(row):
    if _file_type(row) in USE_NOT_STATED_TYPES:
        return "not stated"
    # dev, peer, optional and NULL are all direct.
    return row.get("package_use") or "direct"


def _is_declared_minimum(row, kind):
    """A go.mod requirement or a bare Maven version: a minimum or a preference
    that the build may override."""
    if kind not in ("pinned", "gte"):
        return False
    if _file_type(row) == "go-mod":
        return True
    return (row.get("package_type") == "maven"
            and not row.get("version_operator")
            and (row.get("package_version") or "")[:1].isdigit())


def known_from(row):
    """How the version shown for a row is known."""
    if _file_type(row) in LOCKFILE_TYPES:
        return "lockfile"
    kind = row.get("version_kind")
    if kind == "alias":
        kind, _operator = classify_constraint(_declared_version(row), "npm")
    elif not kind:
        kind, _operator = classify_constraint(row.get("package_version"),
                                              row.get("package_type"))
    if kind == "commit":
        return "exact commit"
    if _is_declared_minimum(row, kind):
        return "declared version"
    if kind == "pinned":
        return "exact pin"
    if kind in _RANGE_KINDS and version_key(row):
        return "range (lowest)"
    return "not stated"


def advisory_count(row):
    """The advisory count, or None when it was never looked up, or was looked up
    for a version the declaration only names as a bound."""
    if _is_only_a_bound(row, row.get("resolved_version")):
        return None
    value = row.get("advisories")
    return value if isinstance(value, int) else None


def package_usage(rows):
    """Totals for one package's rows. First-party references are counted only in
    `first_party`."""
    counted = [row for row in rows if not is_first_party(row)]
    versions = {}
    for row in counted:
        entry = versions.setdefault(version_key(row),
                                    {"repos": set(), "advisories": [], "published": []})
        entry["repos"].add(row.get("_repo_id"))
        if published := (row.get("published_at") or "")[:10]:
            entry["published"].append(published)
        if (count := advisory_count(row)) is not None:
            entry["advisories"].append(count)

    by_version = [{"version": version, "repos": len(entry["repos"]),
                   "advisories": max(entry["advisories"], default=None),
                   # Rows of one version agree; a row saved without a lookup has none
                   "published": min(entry["published"], default=None)}
                  for version, entry in versions.items()]
    by_version.sort(key=lambda v: (-v["repos"], v["version"] is None, v["version"] or ""))
    return {
        "repos": len({row.get("_repo_id") for row in counted}),
        "versions": sum(1 for version in versions if version is not None),
        "usages": len(counted),
        "first_party": len(rows) - len(counted),
        "by_version": by_version,
    }


def _new_view():
    return {"repos": set(), "versions": set(), "usages": 0}


def _add_to_view(view, row, version):
    view["repos"].add(row.get("_repo_id"))
    if version is not None:
        view["versions"].add(version)
    view["usages"] += 1


def package_records(rows):
    """One record per package (ecosystem, normalised name) over every row of a scope.

    `direct` is the same figures over the rows that declare the package (anything
    but transitive or not stated); the record's own figures count every row.
    First-party references are counted only in `first_party`.
    """
    packages = {}
    first_party = {}
    repos = {}
    transitive_repos = {}
    transitive_uses = {}
    for row in rows:
        ecosystem = row.get("package_type")
        if is_first_party(row):
            first_party[ecosystem] = first_party.get(ecosystem, 0) + 1
            continue
        name = row_package_name(row)
        record = packages.setdefault((ecosystem, normalise_name(ecosystem, name)), {
            "ecosystem": ecosystem, "name": name, **_new_view(), "direct": _new_view(),
            "has_direct": False, "has_transitive": False, "has_not_stated": False})
        version = version_key(row)
        _add_to_view(record, row, version)
        repos.setdefault(ecosystem, set()).add(row.get("_repo_id"))
        state = use_state(row)
        if state == "transitive":
            record["has_transitive"] = True
            transitive_repos.setdefault(ecosystem, set()).add(row.get("_repo_id"))
            transitive_uses[ecosystem] = transitive_uses.get(ecosystem, 0) + 1
        elif state == "not stated":
            record["has_not_stated"] = True
        else:
            record["has_direct"] = True
            _add_to_view(record["direct"], row, version)
    return {"packages": packages, "first_party": first_party,
            "repos": {eco: len(ids) for eco, ids in repos.items()},
            "transitive_repos": {eco: len(ids) for eco, ids in transitive_repos.items()},
            "transitive_uses": transitive_uses}


def ecosystem_totals(records):
    """A row per ecosystem, the largest first. `direct`, `only_transitive` and
    `not_stated` add up to `packages`: a package declared anywhere is direct, one
    with a transitive row and nothing stated is only transitive, and the rest have
    a row from a lockfile that does not say. `transitive_uses` is None when no row
    in scope is transitive, which is not the same as 0."""
    totals = {}
    for record in records["packages"].values():
        total = totals.setdefault(record["ecosystem"], {
            "ecosystem": record["ecosystem"], "packages": 0, "versions": 0, "direct": 0,
            "only_transitive": 0, "not_stated": 0})
        total["packages"] += 1
        total["versions"] += len(record["versions"])
        if record["has_direct"]:
            total["direct"] += 1
        elif record["has_transitive"] and not record["has_not_stated"]:
            total["only_transitive"] += 1
        else:
            total["not_stated"] += 1
    for ecosystem in set(records["first_party"]) - set(totals):
        totals[ecosystem] = {"ecosystem": ecosystem, "packages": 0, "versions": 0,
                             "direct": 0, "only_transitive": 0, "not_stated": 0}
    for ecosystem, total in totals.items():
        total["repos"] = records["repos"].get(ecosystem, 0)
        total["transitive_uses"] = records["transitive_uses"].get(ecosystem)
        total["transitive_repos"] = records["transitive_repos"].get(ecosystem, 0)
        total["first_party"] = records["first_party"].get(ecosystem, 0)
    return sorted(totals.values(), key=lambda t: (-t["packages"], t["ecosystem"] or ""))


PAGE_SIZE = 100
LIST_SORTS = ("name", "repos", "versions", "usages")


def name_matches(needle, ecosystem, key):
    """Whether a package's normalised name contains `needle` (stripped, lower case).
    A PyPI name matches however its separators are written."""
    haystack = key.lower()
    return needle in haystack or (
        ecosystem == "pypi" and normalise_name("pypi", needle) in haystack)


def _use_of(record):
    if record["has_direct"]:
        return "direct"
    if record["has_transitive"] and not record["has_not_stated"]:
        return "only transitive"
    return "not stated"


def package_list(records, ecosystem, include_transitive=False, text=None,
                 sort="repos", order=None):
    """The packages of one ecosystem, optionally those whose name contains `text`.

    Counts the rows that declare a package unless `include_transitive`, and leaves
    out a package with no such row. `use` describes the package's rows in scope
    either way. `order` is "asc" or "desc"; unset, names run ascending and the
    counts descending. Ties are by name ascending.
    """
    if sort not in LIST_SORTS:
        raise ValueError(f"sort must be one of {', '.join(LIST_SORTS)}")
    needle = (text or "").strip().lower()
    rows = []
    for (record_ecosystem, key), record in records["packages"].items():
        if record_ecosystem != ecosystem or (needle and not name_matches(needle, ecosystem, key)):
            continue
        view = record if include_transitive else record["direct"]
        if not view["usages"]:
            continue
        rows.append({"name": record["name"], "use": _use_of(record),
                     "repos": len(view["repos"]), "versions": len(view["versions"]),
                     "usages": view["usages"]})
    descending = (order == "desc") if order else sort != "name"
    rows.sort(key=lambda p: (p["name"].lower(), p["name"]))
    if sort != "name":
        rows.sort(key=lambda p: p[sort], reverse=descending)   # a stable sort keeps the name order
    elif descending:
        rows.reverse()
    return rows


def top_packages(records, ecosystem, by="repos", include_transitive=False, limit=20):
    """The packages of one ecosystem used most, by repositories or by versions.
    Counts the rows that declare a package unless `include_transitive`; a package
    with no such row is left out. Ties are by name."""
    return [{key: value for key, value in package.items() if key != "use"}
            for package in package_list(records, ecosystem, include_transitive, sort=by)[:limit]]


def page_of(rows, page, size=PAGE_SIZE):
    """One page of a list, with where it sits. `page` counts from 1 and is clamped
    to the pages there are; an empty list has one empty page."""
    total = len(rows)
    pages = max(1, -(-total // size))
    page = min(max(page, 1), pages)
    start = (page - 1) * size
    shown = rows[start:start + size]
    return {"rows": shown, "page": page, "pages": pages, "total": total,
            "first": start + 1 if shown else 0, "last": start + len(shown)}


def search_packages(records, text, limit=100):
    """Packages whose name contains `text`, ignoring case, across ecosystems, and
    how many matched in all. A PyPI name matches however its separators are written."""
    needle = (text or "").strip().lower()
    if not needle:
        return [], 0
    found = []
    for (ecosystem, key), record in records["packages"].items():
        if name_matches(needle, ecosystem, key):
            found.append({"ecosystem": ecosystem, "name": record["name"],
                          "repos": len(record["repos"]), "versions": len(record["versions"])})
    found.sort(key=lambda p: (-p["repos"], p["ecosystem"] or "", p["name"]))
    return found[:limit], len(found)


def unread_files(dependency_files, outcomes):
    """Why some dependency files in scope may be hiding a use of a package, or
    None when every one was read. A file read and found to declare nothing is
    not counted.

    dependency_files: file_metadata rows tagged as dependency files.
    outcomes: {repo_id: {path: extraction outcome}}.
    """
    counts = {"unreadable": 0, "never_examined": 0, "no_parser": 0}
    for f in dependency_files:
        path = f.get("Provider") or ""
        result = classify(path)
        if result.kind.value in NOT_A_SOURCE_KINDS:
            continue
        if not result.supported:
            counts["no_parser"] += 1
            continue
        outcome = outcomes.get(f.get("_repo_id"), {}).get(path)
        if outcome is None:
            counts["never_examined"] += 1
        elif outcome == "parse_error":
            counts["unreadable"] += 1
        elif outcome not in ("extracted", "empty"):
            # Recorded before kospex could parse this type, so not read since.
            counts["never_examined"] += 1
    total = sum(counts.values())
    return {**counts, "total": total} if total else None


def package_url(scope_id, ecosystem, name, **extra):
    """The package page for one package in a scope. Names are repository text and
    can hold '/', '@', '&' or ':', so everything is URL-encoded."""
    path = "/dependencies/package/" + (quote(scope_id, safe="~") if scope_id else "")
    # No ecosystem searches every one for the name
    query = {**({"ecosystem": ecosystem} if ecosystem else {}), "name": name,
             **{key: value for key, value in extra.items() if value}}
    return f"{path}?{urlencode(query)}"


def _scope_page_url(page, scope_id, options):
    path = f"/dependencies/{page}/" + (quote(scope_id, safe="~") if scope_id else "")
    query = {key: value for key, value in options.items() if value}
    return f"{path}?{urlencode(query)}" if query else path


def summary_url(scope_id, **options):
    """The summary page for a scope. Options left empty are dropped, so a link
    never carries a default."""
    return _scope_page_url("summary", scope_id, options)


def search_url(scope_id, **options):
    """The package search page for a scope (option `q`, the text to find)."""
    return _scope_page_url("search", scope_id, options)
