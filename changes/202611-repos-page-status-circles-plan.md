# /repos/ status circles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/repos/` shows status circles and filters by them in a server or org scope, and the summary's repository circles link to it.

**Architecture:** The two stats queries behind `/repos/` move onto `_developer_source()`, which already falls back to `commits` repo by repo. The route resolves its scope as `/developers/` does, filters rows by status in Python, and leaves sorting, search and paging to DataTables.

**Tech Stack:** FastAPI, Jinja2, SQLite (via sqlite_utils), pytest.

**Spec:** `changes/202611-repos-page-status-circles.md`

## Global Constraints

- SQL must run on SQLite 3.26. No database migration.
- Scope is in the path; `?org_key=` and `?server=` keep working; a path ID wins.
- `?status=` is `active|aging|stale|unmaintained|all`, case-insensitive; anything else is a 400.
- "Unmaintained" reads as **Dormant**; `?status=unmaintained` is the URL value.
- No status (or `all`) lists everything with no circle marked.
- Handlers are tested by calling them directly (no `TestClient`).
- Run tests against this worktree's `src`: a small script in the scratchpad that does
  `sys.path.insert(0, "<worktree>/src")`, `os.chdir("<worktree>")`,
  `sys.exit(pytest.main(sys.argv[1:]))`, run with `python3 -I`. Plain `pytest` tests the main checkout.
- Never pipe pytest through `tail` before a commit.

## Review Focus

- An empty DB or a status with no repos: the page renders with zero circles and a message (Task 2).
- A nested group (`grp/sub`) or a repo with no org: the name reads `grp/sub/svc`, or the repo alone (Task 2).
- `/repos/{repo_id}?status=stale` (a repo summary's circle): redirects, status dropped (Task 2).
- `?org_key=…&status=Stale`: filters, and the circle links come out in path form (Task 2).
- A repo whose stats are missing: its row, active count and developer figures match `commits` (Task 1).

---

### Task 1: Per-repo fallback for the repo queries

**Files:**
- Modify: `src/kospex_query.py` (`repo_summaries`, `active_devs_from_stats`)
- Modify: `src/kweb2.py` (`_repos_page_figures`)
- Test: `tests/test_repos_page_stats.py`

**Interfaces:**
- Consumes: `KospexQuery._developer_source(scope, True, "author_email", None, now) -> (sql, params)`, giving columns `email, repo, _git_server, _git_owner, _git_repo, commits, first_commit, last_commit`.
- Produces: `repo_summaries(org_key=None, server=None)` and `active_devs_from_stats(days=90)` keep their signatures and are now correct with gaps. `_repos_page_figures(kospex, org_key, server)` keeps returning `(rows, active_devs, developers)` until Task 2.

- [ ] **Step 1: Write the failing test**

Replace `test_the_page_falls_back_to_commits_when_stats_have_gaps` (keep its parametrised `gap` ids) with:

```python
def test_a_gap_repo_is_read_from_commits_and_the_rest_from_stats(db, kweb, monkeypatch, gap):
    kq = KospexQuery(kospex_db=db)
    expected = {r["_repo_id"]: r for r in kq.repos()}
    active = kq.active_devs_from_stats()
    db.execute(gap)
    # Proof the other repos still come from developer_stats
    db.execute("UPDATE developer_stats SET total_commits = 1000 "
               "WHERE _repo_id = 'github.com~acme~api' AND author_email = 'old@example.com'")
    db.conn.commit()
    _forbid(monkeypatch, "repos", "developers", "active_devs")

    rows = {r["_repo_id"]: r for r in _page(kweb)["data"]}

    assert set(rows) == set(expected)
    web = "github.com~acme~web"
    for column in ("commits", "authors", "committers", "last_commit", "status"):
        assert rows[web][column] == expected[web][column], column
    assert rows["github.com~acme~api"]["commits"] == 1000 + 2  # dev's 2 rows + old's
    assert {k: v["active_devs"] for k, v in rows.items()} == {
        k: active.get(k, 0) for k in expected}
```

- [ ] **Step 2: Run it** — `tests/test_repos_page_stats.py`. Expected: the two gap cases FAIL (`/repos/ called repos()`).

- [ ] **Step 3: Implement**

- `repo_summaries`: replace the `developer_stats` query with one over `WITH source AS (<_developer_source>)`: `SELECT repo AS _repo_id, SUM(commits) AS commits, COUNT(NULLIF(email, '')) AS authors, MAX(last_commit) AS last_commit FROM source GROUP BY repo`. The scope passed in holds only the non-empty of `org_key` / `server`. The committers query stays.
- `active_devs_from_stats`: same source with scope `{}`, `COUNT(NULLIF(email, ''))` where `julianday(last_commit) > julianday(?)`, grouped by `repo`.
- `_repos_page_figures`: always `repo_summaries`, `developer_statuses`, `active_devs_from_stats`; drop the coverage branch. `developer_statuses` has no fallback, so for the developer table use `developer_list(scope, ...)` rows instead: `kospex.developer_list(scope)[0]`, whose `last_commit` feeds `KospexUtils.repo_stats`. (`scope` is `{}` or the one non-empty key.)
- Update the docstrings that say "only correct while developer_stats_coverage() reports no gaps" for these two methods, and the test module's docstring.

- [ ] **Step 4: Run** `tests/test_repos_page_stats.py tests/test_developers_page_queries.py`. Expected: PASS.

- [ ] **Step 5: Commit** — `kweb: /repos/ reads commits only for repos without current stats`

### Task 2: Scope, status filter, circles and developer line

**Files:**
- Modify: `src/kospex/developers_view.py`, `src/kweb2.py`, `src/templates/repos.html`
- Test: create `tests/test_repos_page.py`; update `tests/test_repos_page_stats.py`

**Interfaces:**
- Produces, in `developers_view`:
  - `parse_status(query_params) -> str | None` (the status check now inside `parse_list_params`, which calls it; same error text; `"all"` is returned as is)
  - `repos_url(scope, **params) -> str` and `developers_url(scope, **params) -> str`, both over `_scoped_url(page, scope, params)`
- Produces, in `kweb2`:
  - `_developers_scope(...)` renamed `_list_scope(kq, id, query_params, email_detail) -> dict`; `/developers/` passes its present base64 message, `/repos/` passes `"Repository lists are per server or org."`
  - `_status_link_circles(counts, url_for, current) -> list[dict]`: the circle-building block now in `_developers_context`, with `counts` keyed by lower-case status and `url_for(status) -> str`; both pages use it
  - `repos.html` context: `data` (filtered rows, each with `name`), `total` (all repos in scope), `all_url`, `circles`, `status` (`None` or one of the four), `status_title_count`, `status_names`, `status_colours` (built as `/developers/` builds them), `dev_counts` (list of `{"count", "name", "url"}` in active, aging, stale, dormant order), `page`, `techs`, plus `scope_context(scope, "Repositories")` when scoped

- [ ] **Step 1: Write the failing tests** in `tests/test_repos_page.py`

Import the `db` and `kweb` fixtures and `REPOS` from `test_repos_page_stats`. Fixture facts: `api` and `svc` are active, `web` is aging; developers are 3 active, 1 dormant (`github.com~acme`: 2 active, 1 dormant).

```python
def _get(kweb, query="", id=None):
    request = Request({"type": "http", "method": "GET", "path": "/repos/",
                       "headers": [], "query_string": query.encode(), "app": kweb.app})
    return kweb.repos(request, id=id)

def _ids(kweb, query="", id=None):
    return {r["_repo_id"] for r in _get(kweb, query, id).context["data"]}

def test_no_status_lists_everything_with_nothing_marked(kweb):
    for query in ("", "status=all"):
        context = _get(kweb, query).context
        assert {r["_repo_id"] for r in context["data"]} == set(REPOS)
        assert context["status"] is None and context["total"] == 3
        assert not any(c["current"] for c in context["circles"])
        assert "data-status-title" not in _get(kweb, query).body.decode()

def test_a_status_filters_the_rows_but_not_the_circles(kweb):
    response = _get(kweb, "status=Aging")
    assert [r["_repo_id"] for r in response.context["data"]] == ["github.com~acme~web"]
    assert [(c["count"], c["url"], c["current"]) for c in response.context["circles"]] == [
        (2, "/repos/?status=active", False), (1, "/repos/?status=aging", True),
        (0, "/repos/?status=stale", False), (0, "/repos/?status=unmaintained", False)]
    assert "data-status-title" in response.body.decode()

def test_an_empty_status_says_so(kweb):
    response = _get(kweb, "status=unmaintained")
    assert response.context["data"] == []
    assert "No dormant repositories" in response.body.decode()

def test_query_scope_links_in_path_form(kweb):
    context = _get(kweb, "org_key=github.com~acme&status=Stale").context
    assert context["data"] == [] and context["total"] == 2
    assert context["circles"][0]["url"] == "/repos/github.com~acme?status=active"
    assert context["all_url"] == "/repos/github.com~acme"

def test_developer_line(kweb):
    line = _get(kweb, id="github.com~acme").context["dev_counts"]
    assert [(d["count"], d["name"], d["url"]) for d in line] == [
        (2, "active", "/developers/github.com~acme?status=active"),
        (0, "aging", "/developers/github.com~acme?status=aging"),
        (0, "stale", "/developers/github.com~acme?status=stale"),
        (1, "dormant", "/developers/github.com~acme?status=unmaintained")]

@pytest.mark.parametrize("id, names", [
    (None, {"acme/api", "acme/web", "beta/sub/svc"}),
    ("github.com", {"acme/api", "acme/web"}),
    ("github.com~acme", {"api", "web"}),
])
def test_names_carry_the_org_outside_an_org(kweb, id, names):
    assert {r["name"] for r in _get(kweb, id=id).context["data"]} == names

def test_a_repo_with_no_org_is_named_alone(db, kweb):
    # insert a repos row and one commit for "go.example.com~~tool" with _git_owner ""
    ...
    assert "tool" in {r["name"] for r in _get(kweb).context["data"]}

@pytest.mark.parametrize("query, id", [
    ("", "github.com~acme~api"), ("repo_id=github.com~acme~api", None),
    ("status=stale", "github.com~acme~api"),
])
def test_a_repo_scope_redirects_to_the_repo(kweb, query, id):
    response = _get(kweb, query, id)
    assert response.status_code == 302
    assert response.headers["location"] == "/repo/github.com~acme~api"

@pytest.mark.parametrize("query, id, code", [
    ("status=busy", None, 400),
    ("", base64.b64encode(b"dev@example.com").decode(), 404),
    ("repo_id=github.com~acme~nope", None, 404),
])
def test_bad_requests(kweb, query, id, code):
    with pytest.raises(HTTPException) as caught:
        _get(kweb, query, id)
    assert caught.value.status_code == code

def test_scoped_pages_have_a_breadcrumb(kweb):
    assert 'aria-label="Breadcrumb"' in _get(kweb, id="github.com").body.decode()
    assert 'aria-label="Breadcrumb"' not in _get(kweb).body.decode()

def test_an_empty_db_renders(db, kweb):
    for table in ("commits", "repos", "developer_stats"):
        db.execute(f"DELETE FROM {table}")
    db.conn.commit()
    response = _get(kweb)
    assert response.status_code == 200
    assert [c["count"] for c in response.context["circles"]] == [0, 0, 0, 0]
```

(The `...` is the two inserts, written like those in the `db` fixture.)

In `tests/test_repos_page_stats.py`, `developer_status` leaves the context: compare `[d["count"] for d in context["dev_counts"]]` with `developer_status_counts(scope)` for the four bands instead, and drop the `Counter` / `repo_stats` imports.

- [ ] **Step 2: Run** both files. Expected: FAIL (no `circles` in context).

- [ ] **Step 3: Implement the route**

Order: `_list_scope` → if `repo_id` in scope, `RedirectResponse("/repo/" + quote(repo_id, safe="~"), status_code=302)` → `parse_status` (`ValueError` → 400, `"all"` → `None`) → queries.

- Row status: `row["status"].lower() == status`. Circle counts come from all rows in scope.
- `name`: `_git_repo` in an org scope or when `_git_owner` is empty, else `f"{owner}/{repo}"`.
- Developer figures: `cached_query("developer_status_counts", lambda: kq.developer_status_counts(scope), **scope)`. `_repos_page_figures` now returns `(rows, active_devs)`; Task 1's `developer_list` call goes.
- `page`, `techs` and the org links as today. Remove `ranges`, `commit_ranges2` call and `developer_status`.

- [ ] **Step 4: Implement the template**, top to bottom:

breadcrumb (when `git_server`) → `h1` "Repositories" → `_scope_label.html` when scoped (replaces the "for owner" and server headings) → org links → "N repositories" linking `all_url` ("1 repository") → `status_circles.status_links(circles)` → "Developers: 4 active · …" with each figure and word a link → when `status`, an `h2` with `data-status-title` and the colour dot, as in `developers.html`, reading "Dormant: 3" → the table, first column `row['name']`, or "No dormant repositories." when `data` is empty → the technology chart. Delete the "Repo Maintenance Status" and "Developer Status" blocks. DataTables stays as is.

- [ ] **Step 5: Run** `tests/test_repos_page.py tests/test_repos_page_stats.py tests/test_developers_page.py tests/test_developers_view.py tests/test_unknown_id_404.py tests/test_repo_org_header.py`. Expected: PASS.

- [ ] **Step 6: Commit** — `kweb: status circles and scope on /repos/`

### Task 3: Summary links, CHANGELOG and verification

**Files:**
- Modify: `src/kweb2.py` (`summary`), `src/templates/summary.html`, `CHANGELOG.md`, `changes/202611-repos-page-status-circles.md`
- Test: `tests/test_repos_page.py`

**Interfaces:**
- Consumes: `developers_view.repos_url(scope, **params)`.
- Produces: `summary.html` context gains `repo_url`; each `repo_circles` entry gains `url`.

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.parametrize("id, base", [
    (None, "/repos/"), ("github.com", "/repos/github.com"),
    ("github.com~acme", "/repos/github.com~acme"),
    ("github.com~acme~api", "/repos/github.com~acme~api"),
])
def test_summary_repo_circles_link_to_each_list(kweb, id, base):
    request = Request({"type": "http", "method": "GET", "path": "/summary/",
                       "headers": [], "query_string": b"", "app": kweb.app})
    response = kweb.summary(request, id=id)
    assert response.context["repo_url"] == base
    assert [c["url"] for c in response.context["repo_circles"]] == [
        f"{base}?status={s}" for s in ("active", "aging", "stale", "unmaintained")]
    assert f'href="{base}?status=aging"' in response.body.decode()
```

- [ ] **Step 2: Run it.** Expected: FAIL with `KeyError: 'repo_url'`.

- [ ] **Step 3: Implement** — build `repo_circles` urls as `dev_circles` are built; pass `repo_url` to the "Repositories" `status_row` in place of `"/repos/"`. The hover and focus effect comes with the `url`.

- [ ] **Step 4: Run it.** Expected: PASS.

- [ ] **Step 5: Docs** — under CHANGELOG `## Unreleased` / `### Changed`, cover: status circles and `?status=` on `/repos/`; summary repository circles are links and Total keeps the scope; `org/repo` names; the developer line replaces both status tables; a repo scope redirects to `/repo/`; bad `?status=` is a 400. Set the design doc's status to implemented.

- [ ] **Step 6: Full suite with a branch kweb** — check a free port with `lsof`, start this worktree's `kweb2:app` with uvicorn on it, point the web tests' `BASE_URL` at it with a pytest plugin, run everything. Expected: no failures; record passed and skipped counts. Then open `/`, `/repos/`, `/repos/github.com`, an org and `/repos/{repo_id}` and check the pages.

- [ ] **Step 7: Commit** — `kweb: link the summary's repository circles to /repos/`
