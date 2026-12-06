# Package Exposure Drill-down Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/dependencies/package/{scope}?ecosystem=&name=` lists every repository and file that uses one package, with versions in use and a CSV download.

**Architecture:** The counting rules are pure functions in a new `src/kospex/package_summary.py`. Two small queries in `KospexQuery` fetch the rows and the extraction outcomes; the handler in `kweb2.py` puts them together and a new template renders them. No migration.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, DataTables, SQLite, pytest.

**Spec:** `changes/202612-package-summary-pages.md`, "Counting rules" and "Pages" section 2. This is PR 2 of 4.

## Global Constraints

- Work in a worktree; run tests with this worktree's `src` first on `sys.path`.
- No migration. SQL must run on SQLite 3.26: no aggregate `FILTER`, use `SUM(CASE ...)`.
- Scopes are all, server, org, repo. Unknown scope 404; developer scope 400; missing or unknown `ecosystem`, or missing `name`, 400.
- Only `latest = 1` rows.
- Package names, versions and paths are untrusted: template autoescaping, never `|safe`; `urlencode` in links; every CSV cell through `krunner_utils.spreadsheet_safe` (CWE-1236); the CSV filename is the fixed `package_usage.csv`.
- A NULL or `""` advisory count is "unknown", never 0.
- Absence must never read as "not exposed": the unread-files warning shows on found and not-found pages alike.
- kweb requires a login: the new routes stay behind it (do not add them to the open list).
- CHANGELOG entry under `## Unreleased`. No customer names, no session URLs. Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Decisions made in this plan (check these)

- **"Known from" order differs from the spec's wording.** The spec lists `exact pin` before `declared version`, but a bare Maven version is classified `pinned`, so that order would never call it declared. The order here is: lockfile, exact commit, declared version, exact pin, range (lowest), not stated.
- **Advisories per version** is the highest known count among that version's rows.
- **The unread-files warning** gives three counts: could not be read, never examined, no parser.

## Review Focus

- A name that differs only in spelling (`Django` / `django`, `typing_extensions` / `typing-extensions`): one package (Task 1, Task 2).
- A name containing `/`, `@` or markup: links round-trip and it shows as text (Task 3).
- A package used only by first-party `workspace` references: rows listed and labelled, all counts 0 (Task 1).
- An npm alias name searched directly: not found as a package; its rows appear under the target (Task 2).
- A version filter that matches nothing: the page renders with an empty table, and the CSV has headings only (Task 3).

---

### Task 1: Counting rules

**Files:**
- Create: `src/kospex/package_summary.py`
- Test: `tests/test_package_summary.py`

**Interfaces:**
- Consumes: `classify()` (`kospex.extractors.registry`), `classify_constraint()` (`kospex.extractors.constraints`), `npm_alias_target()` (`kospex.extractors.npmlock`), `NOT_A_SOURCE_KINDS` (`kospex.dependencies.file_types`), `KospexDependencies().is_concrete_version()` / `.clean_version_spec()` (import inside the function).
- Produces (`row` is a `dependency_data` dict):
  - `LOCKFILE_TYPES = {"pnpm-lock", "npm-lock", "npm-shrinkwrap", "uv-lock", "yarn-lock", "gradle-lockfile"}`
  - `USE_NOT_STATED_TYPES = {"yarn-lock", "gradle-lockfile"}`
  - `normalise_name(ecosystem: str, name: str) -> str`: PyPI per PEP 503, NuGet lower case, others unchanged
  - `row_package_name(row) -> str`: the alias target for `version_kind == "alias"`, else `package_name`
  - `is_first_party(row) -> bool`: `version_kind` in `workspace`, `link`
  - `version_key(row) -> str | None`
  - `use_state(row) -> str`: `"not stated"`, `"transitive"`, else `package_use` or `"direct"`
  - `known_from(row) -> str`: `"lockfile"`, `"exact commit"`, `"declared version"`, `"exact pin"`, `"range (lowest)"`, `"not stated"`
  - `advisory_count(row) -> int | None`
  - `package_usage(rows) -> dict`: `{"repos": int, "versions": int, "usages": int, "first_party": int, "by_version": [{"version": str | None, "repos": int, "advisories": int | None}]}`. All but `first_party` leave first-party rows out. `by_version` is sorted by repos descending, then version.
  - `unread_files(dependency_files, outcomes) -> dict | None`: `{"unreadable": int, "never_examined": int, "no_parser": int, "total": int}`, `None` when `total` is 0. `outcomes` is `{repo_id: {path: outcome}}`.

- [ ] **Step 1: Write the failing tests**

```python
"""Counting rules shared by the package pages."""
import pytest

from kospex import package_summary as ps
from kospex.extractors.registry import REGISTRY


def _r(**kw):
    row = {"_repo_id": "s~o~a", "file_path": "package.json", "package_type": "npm",
           "package_name": "left-pad", "package_version": "1.0.0",
           "resolved_version": "1.0.0", "version_kind": "pinned", "version_operator": "",
           "package_use": "direct", "advisories": 0}
    return {**row, **kw}


def test_file_type_sets_name_registry_entries():
    names = {e.name for e in REGISTRY}
    assert ps.LOCKFILE_TYPES <= names and ps.USE_NOT_STATED_TYPES <= ps.LOCKFILE_TYPES


@pytest.mark.parametrize("eco,a,b", [("pypi", "Typing_Extensions", "typing-extensions"),
                                     ("pypi", "zope..interface", "zope-interface"),
                                     ("nuget", "Newtonsoft.Json", "newtonsoft.json")])
def test_spellings_of_one_package_match(eco, a, b):
    assert ps.normalise_name(eco, a) == ps.normalise_name(eco, b)


def test_npm_names_are_not_normalised():
    assert ps.normalise_name("npm", "a_b") != ps.normalise_name("npm", "a-b")


def test_alias_counts_as_its_target():
    row = _r(package_name="react-17", package_version="npm:react@^17",
             resolved_version="17", version_kind="alias")
    assert ps.row_package_name(row) == "react"
    assert ps.version_key(row) == "17"
    assert ps.known_from(row) == "range (lowest)"


def test_range_and_pin_of_one_version_are_one_version():
    rows = [_r(), _r(_repo_id="s~o~b", package_version="^1.0.0", version_kind="caret")]
    assert ps.package_usage(rows)["versions"] == 1


@pytest.mark.parametrize("kw", [{"version_kind": "latest", "package_version": "latest",
                                 "resolved_version": "latest"},
                                {"version_kind": "catalog", "package_version": "catalog:",
                                 "resolved_version": "catalog:"},
                                {"version_kind": "none", "package_version": "",
                                 "resolved_version": ""}])
def test_no_concrete_version_adds_no_version_but_counts_the_usage(kw):
    usage = ps.package_usage([_r(**kw)])
    assert (usage["versions"], usage["usages"], usage["repos"]) == (0, 1, 1)


def test_lookups_off_rows_still_have_a_version():
    row = _r(package_version="^2.1.0", resolved_version="", version_kind="caret")
    assert ps.version_key(row) == "2.1.0"


def test_commit_pseudo_version_is_kept():
    v = "v0.0.0-20221108145951-dde3591e4b3b"
    row = _r(package_type="go", file_path="go.mod", package_version=v,
             resolved_version=v, version_kind="commit")
    assert (ps.version_key(row), ps.known_from(row)) == (v, "exact commit")


def test_first_party_rows_are_counted_only_as_first_party():
    rows = [_r(version_kind="workspace", package_version="workspace:*",
               resolved_version="workspace:*")]
    usage = ps.package_usage(rows)
    assert (usage["repos"], usage["versions"], usage["usages"], usage["first_party"]) == (0, 0, 0, 1)
    assert usage["by_version"] == []


@pytest.mark.parametrize("path,use,expected", [
    ("yarn.lock", "transitive", "not stated"),
    ("a/gradle.lockfile", "transitive", "not stated"),
    ("package-lock.json", "transitive", "transitive"),
    ("package.json", "dev", "dev"),
    ("package.json", None, "direct")])
def test_use_state(path, use, expected):
    assert ps.use_state(_r(file_path=path, package_use=use)) == expected


@pytest.mark.parametrize("kw,expected", [
    ({"file_path": "package-lock.json"}, "lockfile"),
    ({}, "exact pin"),
    ({"file_path": "pom.xml", "package_type": "maven"}, "declared version"),
    ({"file_path": "go.mod", "package_type": "go", "version_kind": "gte",
      "package_version": "v1.2.3", "resolved_version": "v1.2.3"}, "declared version"),
    ({"file_path": "pom.xml", "package_type": "maven",
      "package_version": "[1.0.0]"}, "exact pin"),
    ({"version_kind": "caret", "package_version": "^1.0.0"}, "range (lowest)"),
    ({"version_kind": "latest", "package_version": "latest",
      "resolved_version": "latest"}, "not stated")])
def test_known_from(kw, expected):
    assert ps.known_from(_r(**kw)) == expected


@pytest.mark.parametrize("raw,expected", [(None, None), ("", None), (0, 0), (3, 3)])
def test_unknown_advisories_are_not_zero(raw, expected):
    assert ps.advisory_count(_r(advisories=raw)) == expected


def test_version_table_takes_the_highest_known_advisory_count():
    rows = [_r(advisories=None), _r(_repo_id="s~o~b", advisories=2),
            _r(package_version="2.0.0", resolved_version="2.0.0", advisories=None)]
    assert ps.package_usage(rows)["by_version"] == [
        {"version": "1.0.0", "repos": 2, "advisories": 2},
        {"version": "2.0.0", "repos": 1, "advisories": None}]


def test_unread_files_counts_each_reason_once():
    files = [{"_repo_id": "r", "Provider": p} for p in
             ("package.json", "x/package.json", "y/package.json", "build.sbt",
              "go.sum", "z/package.json")]
    outcomes = {"r": {"package.json": "parse_error", "x/package.json": "empty",
                      "z/package.json": "extracted"}}
    assert ps.unread_files(files, outcomes) == {
        "unreadable": 1, "never_examined": 1, "no_parser": 1, "total": 3}
    assert ps.unread_files(files[1:2], outcomes) is None
```

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_package_summary.py`
Expected: collection error, no module `kospex.package_summary`

- [ ] **Step 3: Implement `package_summary.py` with the signatures above**

- The file type of a row is `classify(row["file_path"]).extractor.name` (may be `None`).
- `version_key`: first-party → `None`. A `commit` row → `resolved_version` or `package_version`. Otherwise `resolved_version` if concrete; if it is empty, clean `package_version` (the alias target's version for an alias) with `clean_version_spec()` and keep it if concrete.
- `known_from`: "declared version" is a `go.mod` row with kind `gte` or `pinned`, or a `maven` row whose `package_version` starts with a digit, with an empty `version_operator` and kind `pinned` or `gte`. Ranges are `caret`, `tilde`, `gte`, `bounded`, `excluded` with a version key. For an alias, classify the target version with `classify_constraint(v, "npm")` first.
- `unread_files`: skip kinds in `NOT_A_SOURCE_KINDS`; not supported → `no_parser`; supported with no outcome → `never_examined`; `parse_error` → `unreadable`.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_package_summary.py`
Expected: all pass

- [ ] **Step 5: Commit**: `feat: counting rules for the package pages`

---

### Task 2: Queries

**Files:**
- Modify: `src/kospex_query.py` (beside `get_dependencies`)
- Test: `tests/test_package_queries.py`

**Interfaces:**
- Consumes: `normalise_name()`, `row_package_name()`.
- Produces, both scoped with `_apply_request_scope` (developer scope raises `ValueError`):
  - `KospexQuery.package_rows(request_id, ecosystem: str, name: str) -> list[dict]`: `latest = 1` rows of that package, including first-party rows and aliases whose target it is; rows from deleted files removed.
  - `KospexQuery.extraction_outcomes(request_id) -> dict[str, dict[str, str]]`: `{repo_id: {path: outcome}}` from the `latest = 1` `OSI_EXTRACTION` observations, in one query.

A file is **deleted** when `file_metadata` has records for (`_repo_id`, path) and none has `latest = 1`. A file with no record at all is kept.

- [ ] **Step 1: Write the failing tests**

Build the database through production code: `_fresh_home(tmp_path, monkeypatch)` as in `tests/test_kospex_schema.py`, then `KospexSchema.connect_or_create_kospex_db()`. Seed `dependency_data`, `file_metadata` and `observations` rows.

```python
def test_rows_for_every_spelling_of_a_pypi_name(kq):
    assert {r["package_name"] for r in kq.package_rows({}, "pypi", "typing-extensions")} == \
        {"typing_extensions", "Typing.Extensions"}


def test_alias_rows_belong_to_the_target_not_the_alias(kq):
    assert [r["package_name"] for r in kq.package_rows({}, "npm", "react")] == ["react", "react-17"]
    assert kq.package_rows({}, "npm", "react-17") == []


def test_same_name_in_another_ecosystem_is_another_package(kq):
    assert {r["package_type"] for r in kq.package_rows({}, "npm", "requests")} == {"npm"}


def test_rows_from_deleted_files_are_left_out_but_unrecorded_files_kept(kq):
    paths = {r["file_path"] for r in kq.package_rows({}, "npm", "lodash")}
    assert paths == {"package.json", "saved-by-sca/package.json"}   # "gone/package.json" dropped


def test_superseded_rows_are_left_out(kq):
    assert all(r["latest"] == 1 for r in kq.package_rows({}, "npm", "lodash"))


@pytest.mark.parametrize("scope,repos", [
    ({"repo_id": "github.com~acme~a"}, {"github.com~acme~a"}),
    ({"org_key": "github.com~acme"}, {"github.com~acme~a", "github.com~acme~b"}),
    ({"server": "gitlab.com"}, {"gitlab.com~other~c"})])
def test_scopes(kq, scope, repos):
    assert {r["_repo_id"] for r in kq.package_rows(scope, "npm", "express")} == repos


def test_developer_scope_is_refused(kq):
    with pytest.raises(ValueError):
        kq.package_rows({"author_email": "a@example.com"}, "npm", "express")
    with pytest.raises(ValueError):
        kq.extraction_outcomes({"author_email": "a@example.com"})


def test_outcomes_by_repo(kq):
    assert kq.extraction_outcomes({})["github.com~acme~a"] == {"package.json": "extracted"}
```

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_package_queries.py`
Expected: FAIL, `KospexQuery` has no attribute `package_rows`

- [ ] **Step 3: Implement**

`dependency_data` has about 100,000 rows here and no index on name, so never load a whole ecosystem into Python:
- npm: rows with `package_name = name`, plus rows with `version_kind = 'alias'`, filtered by `row_package_name`.
- pypi, nuget: the distinct names of that ecosystem in scope (`group_by`), matched with `normalise_name`, then the rows for each match.
- others: `package_name = name`.

For deleted files, query `file_metadata` once per repository in the result (it is indexed on `_repo_id, latest`). Order rows by `_repo_id`, `file_path`, `package_name`.

- [ ] **Step 4: Run the tests, then time the real database**

Run: `pytest tests/test_package_queries.py`
Expected: all pass

Then time `package_rows({}, "npm", "@types/node")` against `~/kospex/kospex.db` (the busiest package here: 2,122 rows in 78 repositories). Expected: under 2 seconds. Report the figure.

- [ ] **Step 5: Commit**: `feat: query the repositories and files using one package`

---

### Task 3: Page, CSV and links

**Files:**
- Modify: `src/kweb2.py` (routes declared **before** `/dependencies/{id}`), `src/templates/dependencies.html` (package names link to the page), `CHANGELOG.md`
- Create: `src/templates/dependencies_package.html`
- Test: `tests/test_package_page.py`; add the routes to `tests/test_web_endpoints.py`

**Interfaces:**
- Consumes: Tasks 1 and 2; `KospexWeb.get_id_params`, `_require_known_scope`, `KospexWeb.scope_context`, `KospexWeb.dependency_freshness(rows, cache_seconds=url_cache_seconds())`, `download_csv_fastapi(data, filename, fieldnames)`, `krunner_utils.spreadsheet_safe`, `KospexUtils.days_ago` / `development_status`, `registry.package_types()`.
- Produces:
  - `GET /dependencies/package/` and `/dependencies/package/{id}`, query `ecosystem`, `name`, optional `version`, `download`.
  - `package_summary.package_url(scope_id, ecosystem, name, **extra) -> str`: URL-encoded, used by both templates.
  - CSV columns, in order: `repo_id, version_declared, version, known_from, use, advisories, repo_activity, file_path, package_name, first_party`.

Page, top to bottom: `ecosystem / name` and scope; "N repos · N versions · N usages" (and "N first-party references, not counted"); the unread-files warning, worded "Some dependency files here couldn't be read. Not listed does not mean not exposed." followed by the three counts and a link to `/osi/`; "Only each repository's current branch is covered."; Last checked; the version table (each version links to `&version=`); the repository table with columns Repo, Version, Known from, Use, Advisories, Repo activity, File.

Repo links to `/repo/{repo_id}`, File to `/dependencies/{repo_id}?file_path=`. Version shows the declared text. Alias rows show the name as written. Repo activity is `development_status()` of `repos.last_seen`. With no rows the page is a 200 saying the package was not found in this scope, with the same warnings.

- [ ] **Step 1: Write the failing tests**

Call the handler directly (as `tests/test_dependencies_empty_state.py` and `test_generate_repo_id_endpoint.py` do), over the Task 2 database fixture moved into `tests/package_fixtures.py`. Test names and assertions:

```python
def test_page_lists_versions_and_repositories():       # header counts; both tables; File link is urlencoded
def test_scoped_name_round_trips_in_links():           # "@types/node" -> name=%40types%2Fnode, shown as text
def test_markup_in_name_and_path_is_escaped():         # "<img src=x>" never appears raw
def test_not_found_is_200_with_the_warning():          # "not found in this scope" and "does not mean not exposed"
@pytest.mark.parametrize("query", [{}, {"name": "x"}, {"ecosystem": "npm"},
                                   {"ecosystem": "nope", "name": "x"}])
def test_missing_or_unknown_parameters_are_400(query):
def test_developer_scope_is_400():
def test_unknown_repo_is_404():
def test_version_filter_narrows_the_table_but_not_the_header():
def test_version_filter_matching_nothing_renders():    # empty table; CSV is headings only
def test_unknown_advisories_say_unknown():             # not "0"
def test_first_party_rows_are_labelled():
def test_csv_cells_are_spreadsheet_safe():             # file_path "=cmd|x/package.json" -> starts "'="
def test_csv_filename_is_fixed():                      # attachment; filename=package_usage.csv
def test_dependencies_page_links_names():              # alias row links to its target
def test_package_route_is_declared_before_the_scope_route():
    paths = [r.path for r in kweb2.app.routes]
    assert paths.index("/dependencies/package/{id}") < paths.index("/dependencies/{id}")
```

Add to `test_web_endpoints.py`: `/dependencies/package/?ecosystem=npm&name=express` and `("/dependencies/package/{}?ecosystem=npm&name=express", TEST_REPO_ID)`.

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_package_page.py`
Expected: FAIL, no such handler

- [ ] **Step 3: Implement**

Follow `dependencies()` for error handling (re-raise `HTTPException`, `ValueError` → 400) and `dependencies.html` for page structure and DataTables. The CHANGELOG entry goes under `## Unreleased` / `### Added`: "**Package page** (`/dependencies/package/...`) lists every repository and file using one package, with the versions in use, how each version is known, and a CSV download. Package names on `/dependencies/` link to it."

- [ ] **Step 4: Run the whole suite with a branch kweb running**

Start the branch's kweb on a free port (check with `lsof`) and point the web tests at it.
Expected: 0 failed, web tests not skipped. Report passed and skipped counts.

- [ ] **Step 5: Check real packages**

Open the page for `npm`/`@types/node`, `maven`/`junit:junit`, an alias target (`npm`/`@babel/cli`) and a made-up name. Expected: header counts agree with the table rows; the made-up name says not found and still shows the warning.

- [ ] **Step 6: Commit**: `feat: package exposure page with CSV`
