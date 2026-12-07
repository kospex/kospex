# Package Summary Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/dependencies/summary/{scope}` shows what an estate is built from: packages per ecosystem (direct and transitive), a top 20 per ecosystem, and a search across ecosystems.

**Architecture:** One query returns the scope's current dependency rows (deleted files removed). Pure functions in `src/kospex/package_summary.py` turn them into one record per package, then into ecosystem totals, a top 20 and search results. The handler caches the result per scope; a new template renders it. No migration.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, SQLite, pytest.

**Spec:** `changes/202612-package-summary-pages.md`, "Counting rules" and "Pages" section 3. This is PR 3 of 4. PR 2 (#548) built the counting rules and the package page this one links to.

## Global Constraints

- Work in a worktree; run tests with this worktree's `src` first on `sys.path`.
- No migration. SQL must run on SQLite 3.26: no aggregate `FILTER`, use `SUM(CASE ...)`.
- Scopes are all, server, org, repo. Unknown scope 404; developer scope 400.
- Only `latest = 1` rows, with rows from deleted files left out (`#290`).
- First-party (`workspace`, `link`) rows are in no count except their own figure.
- A package is (ecosystem, normalised name); an npm alias counts as its target.
- Package names are untrusted: template autoescaping, never `|safe`, `urlencode` in links (`package_summary.package_url`).
- "Not recorded" is never shown as 0.
- kweb requires a login; the new routes stay behind it.
- CHANGELOG entry under `## Unreleased`. No customer names, no session URLs. Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Measured (the real database, 110,139 current rows, 20,199 package names)

| Step | Time |
|---|---|
| Read every current row (`SELECT *`) | 0.96 s |
| `is_first_party`, `row_package_name`, `version_key`, `use_state` on every row | 0.55 s |
| Deleted files, one query per repository (315 repos) | 1.6 s |
| Deleted files, one query for the whole table | 0.64 s |

About 2 to 3 seconds uncached for the whole estate, so the page caches its result per scope (`cached_query`) and reads the deleted files in one query. The figures the page will show, from a trial run of the same rules: npm 9,837 packages (4,538 direct, 4,414 only transitive, 885 not stated, 10,694 first-party references left out), go 666, maven 1,166, pypi 602, nuget 12. Only 64 repositories have npm transitive rows, 2 have PyPI, 43 have go, none have maven or nuget: "not recorded" and "N of M repositories" matter.

## Decisions made in this plan (check these)

- **Direct, only transitive, not stated.** A package is *direct* if any of its rows has use `direct`, `dev`, `peer` or `optional`; *only transitive* if it has transitive rows and no direct or not stated row; otherwise *not stated*: it has a row from a lockfile that doesn't say (yarn.lock, Gradle lockfile) and no direct row, so it may be direct. The three add up to the packages total. On the real estate 885 npm packages are *not stated*, mostly ones that are transitive in a `package-lock.json` and in a `yarn.lock` in another repository.
- **Top 20 default is direct rows only** (usages, repos and versions counted over direct rows), as the spec says; "include transitive" counts every row. The totals table always counts every row.
- **"Direct" means declared in a manifest, not chosen.** Only lockfiles say transitive (npm, pnpm, uv, Go). A `requirements.txt` that is a `pip freeze` or `pip-compile` output makes PyPI "direct" overstated, and only `uv.lock` marks PyPI rows transitive (2 repositories here). The page says so under the totals table. Treating a `requirements.txt` entry absent from `pyproject.toml` as transitive needs a per-repository rule across two files and is not done here.
- **Sort for the top 20:** "Most repos" and "Most versions", ties by name. Not a ranking of risk.
- **Search** matches a case-insensitive part of the normalised name, lists at most 100 results and says how many matched.
- **Versions in the totals** is the sum over packages of distinct versions in use (a package's versions, not versions across the estate).
- **No ecosystem filter or CSV here.** `?ecosystem=` is PR 4; the top 20 heading links to it only once PR 4 exists.

## Review Focus

- An ecosystem with no transitive rows in scope shows "not recorded", not 0 (Task 1, Task 3).
- A scope where only some repositories have transitive rows says how many (Task 1, Task 3).
- A monorepo's packages that refer to each other (`workspace`): in no package count, shown as one separate figure (Task 1).
- `Typing_Extensions` and `typing-extensions`, or an npm alias and its target, are one package in the totals and the search (Task 1).
- A search for text that matches nothing, or contains markup or `%`: the page renders, escaped (Task 3).

---

### Task 1: Aggregation rules

**Files:**
- Modify: `src/kospex/package_summary.py`
- Test: `tests/test_package_inventory.py`

**Interfaces:**
- Consumes: `normalise_name`, `row_package_name`, `is_first_party`, `version_key`, `use_state` (PR 2).
- Produces (`rows` are `dependency_data` dicts):
  - `package_records(rows) -> dict`: `{"packages": {(ecosystem, name): record}, "first_party": {ecosystem: int}, "repos_with_transitive": {ecosystem: int}, "repos": {ecosystem: int}}`. A record is `{"ecosystem", "name", "repos": set, "versions": set, "usages": int, "direct": {"repos": set, "versions": set, "usages": int}, "has_direct": bool, "has_transitive": bool, "has_not_stated": bool}`. `name` is the alias target as first written; the key uses `normalise_name`. Rows with no concrete version add a usage and a repo, not a version.
  - `ecosystem_totals(records) -> list[dict]`, sorted by packages descending: `{"ecosystem", "packages", "versions", "repos", "direct", "only_transitive", "not_stated", "transitive_uses": int | None, "transitive_repos": int, "first_party": int}`. `transitive_uses` is `None` when the ecosystem has no transitive row.
  - `top_packages(records, ecosystem, by="repos"|"versions", include_transitive=False, limit=20) -> list[dict]`: `{"name", "repos", "versions", "usages"}`, over direct rows unless `include_transitive`; a package with no rows in that view is left out; ties by name.
  - `search_packages(records, text, limit=100) -> tuple[list[dict], int]`: matching `{"ecosystem", "name", "repos", "versions"}` (all rows counted), and the number that matched in all.

- [ ] **Step 1: Write the failing tests** in `tests/test_package_inventory.py`, using the `_r(**kw)` row helper from `tests/test_package_summary.py`:

```python
def test_a_package_is_counted_once_across_spellings_and_aliases(): ...
    # Typing_Extensions + typing-extensions (pypi) and react + react-17 alias (npm) -> 1 package each
def test_first_party_rows_are_only_a_separate_figure(): ...
    # workspace row: packages 0, usages 0, totals first_party 1
def test_direct_only_transitive_and_not_stated_add_up_to_packages(): ...
    # package.json dev -> direct; package-lock transitive only -> only_transitive; yarn.lock only -> not_stated
def test_a_package_direct_somewhere_is_not_only_transitive(): ...
def test_no_transitive_rows_means_none_not_zero(): ...
    # totals["transitive_uses"] is None, transitive_repos == 0
def test_transitive_repos_counts_the_repositories_that_have_transitive_rows(): ...
def test_versions_total_sums_each_packages_distinct_versions(): ...
    # ^1.0.0 and 1.0.0 are one version; "latest" adds none
def test_top_packages_counts_direct_rows_by_default(): ...
def test_top_packages_include_transitive_counts_every_row(): ...
def test_top_packages_sorts_by_repos_or_versions_with_ties_by_name_and_limits(): ...
def test_top_packages_never_mixes_ecosystems(): ...
def test_search_matches_part_of_a_normalised_name_across_ecosystems(): ...
    # "typing" finds pypi typing_extensions; case-insensitive; reports the match count when limited
def test_search_with_no_match_is_empty(): ...
```

Fill each body with rows that make the assertion exact; every test name above is a rule from the spec.

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_package_inventory.py`
Expected: FAIL, no `package_records`

- [ ] **Step 3: Implement** the four functions in one pass over the rows. `is_first_party` first; then key by `(row["package_type"], normalise_name(...))` of `row_package_name`; `use_state` decides direct, transitive or not stated.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_package_inventory.py tests/test_package_summary.py`
Expected: all pass

- [ ] **Step 5: Commit**: `feat: aggregate dependency rows into packages and ecosystem totals`

---

### Task 2: Inventory query

**Files:**
- Modify: `src/kospex_query.py` (beside `package_rows`)
- Test: `tests/test_package_queries.py` (extend)

**Interfaces:**
- Consumes: `_apply_request_scope`, `_current_dependency_rows` shape.
- Produces: `KospexQuery.package_inventory(request_id) -> list[dict]`: every `latest = 1` row in scope with only the columns the rules read (`_repo_id`, `file_path`, `package_type`, `package_name`, `package_version`, `resolved_version`, `version_kind`, `version_operator`, `package_use`), rows from deleted files left out. Developer scope raises `ValueError`. Also `_deleted_files_in(repo_ids) -> set[(repo_id, path)]`: one query, then filtered to `repo_ids`; `_deleted_files` and `package_rows` keep their results.

- [ ] **Step 1: Write the failing tests** against the fixture in `tests/package_fixtures.py`:

```python
def test_inventory_has_every_current_row_in_scope(kq): ...          # whole estate, superseded rows absent
def test_inventory_leaves_out_deleted_files_but_keeps_unrecorded_ones(kq): ...   # as package_rows
def test_inventory_scopes(kq, scope, repos): ...                    # repo, org, server (parametrized)
def test_inventory_refuses_a_developer_scope(kq): ...               # ValueError
def test_inventory_carries_the_columns_the_rules_read(kq): ...      # version_key/use_state/known_from do not raise on every row
```

- [ ] **Step 2: Run them to see them fail**: `pytest tests/test_package_queries.py` → no `package_inventory`

- [ ] **Step 3: Implement** with `KospexData` (select the nine columns, `latest = 1`, scope). Read deleted files with one grouped query over `file_metadata` and keep only the repositories present; do not query per repository.

- [ ] **Step 4: Run the tests, then time the real database**

Run: `pytest tests/test_package_queries.py`
Expected: all pass. Then time `package_inventory({})` followed by `package_records` against `~/kospex/kospex.db`. Expected: under 3 seconds. Report the figure.

- [ ] **Step 5: Commit**: `feat: query every current dependency row in a scope`

---

### Task 3: Page, search and links

**Files:**
- Modify: `src/kweb2.py` (routes declared **before** `/dependencies/{id}`), `src/templates/dependencies.html` (link to the summary), `CHANGELOG.md`
- Create: `src/templates/dependencies_summary.html`
- Test: `tests/test_package_summary_page.py`; add the routes to `tests/test_web_endpoints.py`

**Interfaces:**
- Consumes: Tasks 1 and 2, `cached_query`, `_require_known_scope`, `KospexWeb.get_id_params`, `KospexWeb.scope_context`, `package_summary.package_url`, `package_summary.unread_files`, `KospexQuery.extraction_outcomes`, `get_dependency_files`.
- Produces: `GET /dependencies/summary/` and `/dependencies/summary/{id}`, query `q` (search), `by` (`repos` or `versions`, default `repos`), `transitive` (`1`). Any other `by` value is a 400.

Page, top to bottom: "Your estate consumes N packages (about N package versions). May include some of your own." (the scope's name instead of "Your estate" for a server, org or repo); the unread-files warning (as the package page); "Only each repository's current branch is covered. Versions are those declared, which for a range is the lowest it allows, not necessarily what is installed."; the totals table (Ecosystem, Packages, Versions, Repos, Direct, Only transitive, Transitive uses; "not recorded" where `None`; "N of M repos" under Transitive uses when only some repositories have it; first-party references as a note under the table, and a note that "direct" means declared in a manifest, so a generated `requirements.txt` can overstate it); the search box and its results (ecosystem, package, repos, versions, each linking to the package page); one top-20 table per ecosystem with "Most repos / Most versions" and "include transitive" as links that keep the other options. Link to this page from `/dependencies/` ("Summary of packages in use").

- [ ] **Step 1: Write the failing tests** (call the handler directly, as `tests/test_package_page.py` does):

```python
def test_totals_say_how_many_packages_and_versions(): ...
def test_the_totals_table_has_a_row_per_ecosystem(): ...
def test_an_ecosystem_with_no_transitive_data_says_not_recorded(): ...
def test_partial_transitive_data_says_how_many_repositories(): ...
def test_first_party_references_are_a_note_not_a_package(): ...
def test_the_unread_files_warning_is_shown(): ...
def test_top_20_is_per_ecosystem_and_direct_only_by_default(): ...
def test_by_versions_and_include_transitive_change_the_table_and_keep_each_other(): ...
def test_search_lists_matches_that_link_to_the_package_page(): ...
def test_search_with_no_match_says_so(): ...
def test_markup_and_percent_in_search_and_names_are_escaped(): ...
def test_a_scope_names_itself_in_the_heading(): ...
def test_an_empty_scope_renders(): ...
@pytest.mark.parametrize("query", [{"by": "nope"}]) def test_bad_parameters_are_400(query): ...
def test_developer_scope_is_400(): ...
def test_unknown_repo_is_404(): ...
def test_summary_route_is_declared_before_the_scope_route(): ...
def test_dependencies_page_links_to_the_summary(): ...
```

Add to `test_web_endpoints.py`: `/dependencies/summary/`, `/dependencies/summary/{}` with `TEST_REPO_ID`, and `/dependencies/summary/?q=react`.

- [ ] **Step 2: Run them to see them fail**: `pytest tests/test_package_summary_page.py` → no such handler

- [ ] **Step 3: Implement.** Follow `dependencies_package()` for error handling and `dependencies_package.html` for layout and classes. Cache `package_records(package_inventory(params))` per scope with `cached_query`; search, sorting and the top 20 are cheap and run per request. CHANGELOG under `## Unreleased` / `### Added`: "**Package summary** (`/dependencies/summary/...`) shows how many packages an estate consumes per ecosystem (direct and transitive), the 20 most used in each, and a search across ecosystems."

- [ ] **Step 4: Run the whole suite with a branch kweb running**

Start the branch's kweb on a free port (check with `lsof`) and point the web tests at it. Expected: 0 failed, web tests not skipped. Report passed and skipped counts.

- [ ] **Step 5: Check the real estate**

Open the page for the whole estate, one organisation and one repository, and search `braces` and `requests`. Expected: npm shows about 9,800 packages, maven and nuget say "not recorded" for transitive, the npm row says "64 of N repos", and the first-party figure is about 10,700. Report the load time cold and cached.

- [ ] **Step 6: Commit**: `feat: package summary page with top 20 and search`
