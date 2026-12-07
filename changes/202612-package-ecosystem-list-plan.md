# Package List per Ecosystem Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/dependencies/summary/{scope}?ecosystem=npm` lists every package of one ecosystem in scope, 100 to a page, with sort, a name filter, "include transitive" and a CSV of the whole filtered list.

**Architecture:** The package records PR 3 caches per scope already hold every figure. A pure function in `src/kospex/package_summary.py` filters, sorts and pages them; `top_packages` becomes a thin wrapper over it. The summary handler gains an `ecosystem` branch and a new template renders the list. No new query, no migration.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, pytest.

**Spec:** `changes/202612-package-summary-pages.md`, "Pages" section 4. This is PR 4 of 4. PR 3 (#555) built the records, the summary page and the search page.

## Global Constraints

- Work in a worktree; run tests with this worktree's `src` first on `sys.path`.
- No migration; no new SQL.
- Scopes are all, server, org, repo. Unknown scope 404; developer scope 400; an `ecosystem` that is not one of `package_types()`, a bad `sort`, a bad `order` or a bad `page` is 400.
- Package names are untrusted: autoescaping, never `|safe`, `urlencode` in links (`package_summary.package_url`), every CSV cell through `krunner_utils.spreadsheet_safe` (CWE-1236), and a fixed CSV filename built from the validated ecosystem.
- All state is in the query string, so every link is shareable.
- "Not recorded" is never 0; the unread-files warning shows on this page as on the others.
- CHANGELOG entry under `## Unreleased`. No customer names, no session URLs. Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Decisions made in this plan (check these)

- **Same route, `ecosystem` option.** `/dependencies/summary/{scope}?ecosystem=npm`, as the spec says, not a new path.
- **Default is the packages with a direct use, as for the top 20.** On the real estate that is 4,538 of npm's 9,837 packages. The page says "4,538 of 9,837 packages declare it directly" and offers "Include transitive" for the rest. The count above the table always says which view it is.
- **Columns:** Package, Use (`direct`, `only transitive`, `not stated`, from the package's rows in scope, not the view), Repos, Versions, Usages. Repos, Versions and Usages count the rows of the chosen view, as the top 20 does.
- **Sort:** `sort=name|repos|versions|usages` and `order=asc|desc`. Defaults: `repos` descending, ties by name. A header link toggles the order; `name` starts ascending, the others descending.
- **Filter** is the search rule from PR 3 (part of a name, case-insensitive, PyPI separators ignored) applied inside the ecosystem. It is a filter on this list, not the search page.
- **Paging:** 100 a page, `page` from 1. A page past the last shows the last. `page=0`, negative or not a number is a 400.
- **CSV** (`download=true`) is the whole filtered and sorted list, not the page: `ecosystem, package, use, repos, versions, usages`, file `packages_{ecosystem}.csv`. **Note beside the download link:** the page says the CSV has every package in the current view and filter, not just the page shown, and a test checks the note is there.
- **Links in:** the ecosystem names in the totals table and a "See all N packages" line under each top 20 go to the list. PR 3's anchors to the top 20 go away.

## Review Focus

- A page past the last, `page=0` and `page=abc`: last page, 400, 400 (Task 1, Task 2).
- An ecosystem that exists but has no packages in scope: 200 with a message, an empty CSV with headings only (Task 2).
- A package name that starts with `=`, `+`, `-` or `@` in the CSV, and one with `<`, `&` or `/` on the page (Task 2).
- The list's length equals the totals table: the direct view equals "Direct", include transitive equals "Packages" (Task 1).
- A filter or sort changed while on page 3: the link returns to page 1 (Task 2).

---

### Task 1: List rules

**Files:**
- Modify: `src/kospex/package_summary.py`
- Test: `tests/test_package_inventory.py` (extend)

**Interfaces:**
- Consumes: `package_records()` output, `normalise_name`.
- Produces:
  - `PAGE_SIZE = 100`, `LIST_SORTS = ("name", "repos", "versions", "usages")`.
  - `name_matches(text, ecosystem, key) -> bool`: the part-of-a-name rule `search_packages` uses, with `text` already stripped and lower case; `search_packages` calls it.
  - `package_list(records, ecosystem, include_transitive=False, text=None, sort="repos", order=None) -> list[dict]`: `{"name", "use", "repos", "versions", "usages"}`. Without `include_transitive`, only packages with a direct row; `use` is `direct` if `has_direct`, else `only transitive` if `has_transitive` and not `has_not_stated`, else `not stated`. `order` is `"asc"` or `"desc"`; `None` is `asc` for `name` and `desc` for the others. Ties by name ascending.
  - `top_packages(records, ecosystem, by="repos", include_transitive=False, limit=20)`: unchanged result, now `package_list(...)[:limit]` with the `use` key left out.
  - `page_of(rows, page, size=PAGE_SIZE) -> dict`: `{"rows", "page", "pages", "total", "first", "last"}`; `page` is clamped to `1..pages` (`pages` is at least 1); `first` and `last` are the 1-based positions of the rows shown, 0 for an empty list.

- [ ] **Step 1: Write the failing tests** (the `_r` and `_lock` helpers are in the file):

```python
def test_list_counts_match_the_totals_table(): ...
    # package_list direct view length == totals["direct"]; include_transitive length == totals["packages"]
def test_list_use_is_direct_only_transitive_or_not_stated(): ...
def test_list_views_count_direct_rows_unless_transitive_is_included(): ...
def test_list_filters_by_part_of_a_name_inside_the_ecosystem(): ...   # pypi "typing_ext" finds Typing-Extensions; an npm package of the same text is not in the pypi list
def test_list_sorts_by_each_column_in_either_order_with_ties_by_name(): ...
def test_list_defaults_to_repos_descending_and_name_ascending(): ...
def test_top_packages_is_the_head_of_the_list(): ...    # existing top_packages tests still pass
def test_page_of_slices_and_clamps(): ...    # 250 rows: pages 3, page 9 -> 3, page 3 has 50 rows, first 201, last 250
def test_page_of_an_empty_list_has_one_empty_page(): ...    # pages 1, first 0, last 0
```

Fill each body with rows that make the assertion exact.

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_package_inventory.py`
Expected: FAIL, no `package_list`

- [ ] **Step 3: Implement** the four functions; move the matching rule out of `search_packages` into `name_matches` and make `top_packages` call `package_list`.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_package_inventory.py tests/test_package_summary_page.py`
Expected: all pass (the existing top 20 and search tests are the regression guard)

- [ ] **Step 5: Commit**: `feat: filter, sort and page the packages of one ecosystem`

---

### Task 2: Page, CSV and links

**Files:**
- Modify: `src/kweb2.py` (`dependencies_summary` gains the branch), `src/kospex/package_summary.py` (`summary_url` is reused), `src/templates/dependencies_summary.html` (links in), `CHANGELOG.md`
- Create: `src/templates/dependencies_summary_list.html`
- Test: `tests/test_package_list_page.py`; add the routes to `tests/test_web_endpoints.py`

**Interfaces:**
- Consumes: Task 1; `_package_records_for`, `package_types()`, `download_csv_fastapi`, `spreadsheet_safe`, `package_summary.summary_url` / `package_url` / `unread_files`, `ecosystem_totals`.
- Produces: `dependencies_summary(request, id=None, by="repos", transitive=None, ecosystem=None, q=None, sort=None, order=None, page=1, download=None)`. With `ecosystem` it returns the list; without it, the summary as before. `by` is still the top 20's sort and is ignored by the list, `sort` and `order` are the list's.

Page, top to bottom: the heading "`npm` packages in `scope`"; "N of M packages" (the view, then "declare it directly" or "in all"), the "Include transitive" / "Direct only" toggle, the name filter box and a "Download CSV" link; the unread-files warning; the notes from the summary (current branch only, declared versions, "direct" means declared); the table with sortable headers; "Showing 101 to 200 of 4,538" with Previous and Next links; a link back to the summary. Every link keeps the other options and goes to page 1 when the filter, sort, order or view changes.

- [ ] **Step 1: Write the failing tests** (call the handler directly, as `tests/test_package_summary_page.py` does):

```python
def test_the_list_names_the_ecosystem_the_view_and_the_counts(): ...
def test_the_list_links_each_package_to_its_package_page(): ...
def test_include_transitive_adds_the_only_transitive_packages(): ...
def test_the_filter_keeps_the_view_and_sort_and_returns_to_page_1(): ...
def test_header_links_toggle_the_order_and_return_to_page_1(): ...
def test_paging_shows_100_a_page_and_links_between_pages(): ...     # insert 250 npm rows
def test_a_page_past_the_last_shows_the_last(): ...
@pytest.mark.parametrize("query", [{"sort": "nope"}, {"order": "sideways"}, {"page": 0}, {"page": -1}]) def test_bad_options_are_400(query): ...
def test_an_unknown_ecosystem_is_400(): ...
def test_an_ecosystem_with_no_packages_in_scope_is_200_with_a_message(): ...
def test_markup_in_a_package_name_and_the_filter_is_escaped(): ...
def test_the_unread_files_warning_is_shown(): ...
def test_csv_is_the_whole_filtered_sorted_list_not_the_page(): ...    # 250 rows, filter keeps 120 -> 120 CSV rows
def test_csv_cells_are_spreadsheet_safe(): ...    # a package named "=cmd|x" starts "'="
def test_csv_of_an_empty_list_is_headings_only(): ...
def test_csv_filename_is_fixed_from_the_ecosystem(): ...    # attachment; filename=packages_npm.csv
def test_the_summary_links_each_ecosystem_to_its_list(): ...    # totals table and "See all N packages"
def test_a_developer_scope_is_400_and_an_unknown_repo_is_404(): ...
```

Add to `test_web_endpoints.py`: `/dependencies/summary/?ecosystem=npm`, `/dependencies/summary/?ecosystem=npm&q=react&sort=name`, and `("/dependencies/summary/{}?ecosystem=npm", TEST_REPO_ID)`.

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_package_list_page.py`
Expected: FAIL, the handler takes no `ecosystem`

- [ ] **Step 3: Implement.** Validate every option before reading the records (400), then branch on `ecosystem`. Build the CSV from the full `package_list`, each cell through `spreadsheet_safe`, passing `fieldnames` so an empty list is headings only. CHANGELOG under `## Unreleased` / `### Added`: "**Package list** (`/dependencies/summary/...?ecosystem=npm`) lists every package of one ecosystem, 100 to a page, sortable and filterable by name, with a CSV download."

- [ ] **Step 4: Run the whole suite with a branch kweb running**

Start the branch's kweb on a free port (check with `lsof`) and point the web tests at it. Expected: 0 failed, web tests not skipped. Report passed and skipped counts.

- [ ] **Step 5: Check the real estate**

Open npm for the whole estate (about 4,538 packages direct, 9,837 with transitive), one organisation and one repository; sort by each column, filter `types`, go to the last page, download the CSV and count its rows against the page. Expected: the counts agree with the summary's totals table. Report the load time cold and cached.

- [ ] **Step 6: Commit**: `feat: package list per ecosystem with sort, filter, paging and CSV`
