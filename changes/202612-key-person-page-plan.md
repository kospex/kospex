# Key Person Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/key-person/{repo_id}` says who is top all time and who is top active, offers Top 5 / 10 / All, and has the Developers-style breadcrumb.

**Architecture:** A new pure module turns `KospexQuery.key_person(top=None)` rows into the page's rows and heading. The route calls it, and the template renders it. No query or CLI change.

**Tech Stack:** FastAPI, Jinja2, Tailwind, DataTables, pytest.

**Spec:** `changes/202612-key-person-page.md`

## Global Constraints

- Branch or worktree off `main`, never commit this work on `main`. In a worktree run `PYTHONPATH=$PWD/src pytest`.
- `?top=` is `5`, `10` or `all`. Default 5, and any other value means 5.
- Heading: `Top 5 of all time and top 5 active (last 90 days)` (10 likewise), or `All authors`.
- Columns: Author, `Top N in` (`Active` when All), Commits, Merges, % Commits, Active Commits, % Active, Tenure (Years), First Commit, Last Commit.
- Labels: `All time`, `Active`, `All time · Active`.
- `kospex key-person` and `krunner key-person` output does not change.
- No "View commits" link and no Commit Summary. Developer Status is unchanged.

## Review Focus

- Repo whose only commits are merges: page renders, no rows labelled (Task 1).
- Nobody active in 90 days: five all-time rows, no `Active` (Task 1).
- Tie in active commits at the cut-off: the one with more all-time commits wins, and exactly N are marked (Task 1).
- `?top=ALL`, `?top=0`, `?top=abc`: no 500 (Task 1).
- Switching Top N keeps the table sorted by Commits, not by the new label column (Task 2).

---

### Task 1: Selection and labels

**Files:**
- Create: `src/kospex/key_person_view.py`
- Test: `tests/test_key_person_view.py`

**Interfaces:**
- Consumes: rows from `KospexQuery.key_person(repo_id=..., top=None)`: dicts with `author`, `commits`, `active_commits`, ordered by `commits` descending.
- Produces:
  - `TOP_CHOICES = ("5", "10", "all")`
  - `parse_top(value: str | None) -> int | None` (`None` means all; case-insensitive)
  - `build(authors: list[dict], top: int | None) -> list[dict]`: copies of the rows, each with a `label` str, in input order
  - `heading(top: int | None) -> str`

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from kospex import key_person_view as view


def _a(name, commits, active=0):
    return {"author": name, "commits": commits, "active_commits": active}


def _labels(authors, top):
    return {r["author"]: r["label"] for r in view.build(authors, top)}


@pytest.mark.parametrize("value,expected", [
    (None, 5), ("5", 5), ("10", 10), ("all", None), ("ALL", None),
    ("0", 5), ("7", 5), ("abc", 5), ("", 5)])
def test_parse_top(value, expected):
    assert view.parse_top(value) == expected


def test_labels_and_extra_active_rows():
    authors = [_a("a", 100, 50)] + [_a(n, c) for n, c in zip("bcde", (90, 80, 70, 60))] + [
        _a("f", 10, 9), _a("g", 5)]
    assert _labels(authors, 5) == {
        "a": "All time · Active", "b": "All time", "c": "All time",
        "d": "All time", "e": "All time", "f": "Active"}


def test_active_tie_goes_to_more_all_time_commits():
    authors = [_a(f"t{i}", 100 - i) for i in range(5)] + [
        _a(f"x{i}", 50 - i, 3) for i in range(6)]
    got = _labels(authors, 5)
    assert [n for n, l in got.items() if l == "Active"] == ["x0", "x1", "x2", "x3", "x4"]


def test_merge_only_authors_are_never_labelled():
    assert view.build([_a("m", 0)], 5) == []
    assert _labels([_a("m", 0)], None) == {"m": ""}


def test_nobody_active():
    authors = [_a(f"t{i}", 10 - i) for i in range(7)]
    assert list(_labels(authors, 5).values()) == ["All time"] * 5


def test_all_marks_only_active_and_keeps_everyone():
    assert _labels([_a("a", 9, 1), _a("b", 8)], None) == {"a": "Active", "b": ""}


def test_input_rows_are_not_mutated():
    authors = [_a("a", 1)]
    view.build(authors, 5)
    assert "label" not in authors[0]


def test_heading():
    assert view.heading(5) == "Top 5 of all time and top 5 active (last 90 days)"
    assert view.heading(10) == "Top 10 of all time and top 10 active (last 90 days)"
    assert view.heading(None) == "All authors"
```

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_key_person_view.py -v`. Expected: FAIL, cannot import `key_person_view`.
- [ ] **Step 3:** Implement the module. All-time set: first `top` rows with `commits > 0`. Active set: rows with `active_commits > 0`, stably sorted by `active_commits` descending, first `top`. With `top` set, return only rows in either set.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit `feat(kweb): work out top all-time and active authors for key person`.

### Task 2: Route, template and docs

**Files:**
- Modify: `src/kweb2.py` (`key_person` route and imports)
- Modify: `src/templates/key_person.html`
- Modify: `docs/kweb/index.md:97`, `CHANGELOG.md`
- Test: `tests/test_key_person_page.py`

**Interfaces:**
- Consumes: Task 1's `TOP_CHOICES`, `parse_top`, `build`, `heading`; `KospexWeb.scope_context({"repo_id": repo_id}, "Key Person")`.
- Produces: template context `repo_id`, `key_people`, `developer_status`, `top` (`"5"`, `"10"` or `"all"`), `heading`, plus the scope context.

- [ ] **Step 1: Write the failing tests**

```python
import re

import pytest
from starlette.requests import Request

from test_repos_page_stats import db, kweb  # noqa: F401 (fixtures)

API = "github.com~acme~api"


def _html(kweb, query=""):
    request = Request({"type": "http", "method": "GET", "path": f"/key-person/{API}",
                       "headers": [], "query_string": query.encode(), "app": kweb.app})
    return kweb.key_person(request, repo_id=API).body.decode()


def test_header_and_removed_summary(db, kweb):
    html = _html(kweb)
    assert 'aria-label="Breadcrumb"' in html and ">Key Person</span>" in html
    assert "Commit Summary" not in html
    assert "/commits/?repo_id=" not in html
    assert "Developer Status" in html


def test_column_order(db, kweb):
    table = re.search(r'id="key_people_table".*?</thead>', _html(kweb), re.S).group()
    headers = [" ".join(h.split()) for h in re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)]
    assert headers == ["Author", "Top 5 in", "Commits", "Merges", "% Commits",
                       "Active Commits", "% Active", "Tenure (Years)",
                       "First Commit", "Last Commit"]


@pytest.mark.parametrize("query,selected,heading", [
    ("", "5", "Top 5 of all time and top 5 active (last 90 days)"),
    ("top=10", "10", "Top 10 of all time and top 10 active (last 90 days)"),
    ("top=all", "all", "All authors"),
    ("top=abc", "5", "Top 5 of all time and top 5 active (last 90 days)"),
])
def test_selector_and_heading(db, kweb, query, selected, heading):
    html = _html(kweb, query)
    assert heading in html
    assert re.search(rf'<option value="{selected}"\s+selected', html)


def test_labels_are_rendered_and_commits_stays_the_sort(db, kweb):
    html = _html(kweb)
    assert "All time · Active" in html
    assert 'order: [[2, "desc"]]' in html
```

- [ ] **Step 2:** Run `PYTHONPATH=$PWD/src pytest tests/test_key_person_page.py -v`. Expected: FAIL.
- [ ] **Step 3: Route.** Import `from kospex import key_person_view`. After `_require_known_scope`, read `request.query_params.get("top")` (not a new function argument: tests call the handler directly). Call `kospex.key_person(repo_id=repo_id, top=None)`. Drop `commit_ranges` and `ranges`.
- [ ] **Step 4: Template.**
  - Header as in `developers.html`: breadcrumb, `h1` "Key Person" with the same classes, then `_scope_label.html`.
  - Delete the Commit Summary card and the `#commits_table` script.
  - `<form method="get">` with `<label for="top">Show top</label>`, `<select id="top" name="top">` offering 5, 10, All, submitting on change.
  - Card heading `{{ heading }}`. Reorder columns. Label header is `Active` when `top == "all"`.
  - Sort becomes `order: [[2, "desc"]]`. Keep the merge footnote.
- [ ] **Step 5: Docs.** `docs/kweb/index.md` row becomes "Top authors of all time and of the last 90 days (top 5, 10 or all)". Add a `## Unreleased` / `### Changed` CHANGELOG entry saying the same, plus that Commit Summary is gone.
- [ ] **Step 6:** Run `PYTHONPATH=$PWD/src pytest tests/test_key_person_page.py tests/test_unknown_id_404.py -v`, expected PASS. Then start the branch's kweb on a free port (`lsof` check first; :8000 serves the main checkout), open the jackson-databind page with each option, and run full `pytest` with a kweb up. Report the skip count.
- [ ] **Step 7:** Commit `feat(kweb): label all-time and active authors on the key person page`.
