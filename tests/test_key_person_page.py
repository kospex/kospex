"""kweb's /key-person/ page, rendered by calling the handler.

Design: changes/202612-key-person-page.md
"""
import re
from pathlib import Path

import pytest
from starlette.requests import Request

from test_repos_page_stats import db, kweb  # noqa: F401 (fixtures)
from test_repos_present import _commit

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
    headers = [" ".join(h.split()) for h in re.findall(r"<th\b[^>]*>(.*?)</th>", table, re.S)]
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


def _bus_factor(html, name):
    return re.search(rf'data-bus-factor="{name}">\s*([^<]*?)\s*<', html).group(1)


def test_bus_factors_exclude_bots_and_are_explained(db, kweb):
    # old@ now has 5 of 11 human commits; the bot would make both factors 1
    for i in range(4):
        _commit(db, API, "old@example.com", 500, f"old{i}")
    for i in range(4):
        _commit(db, API, f"n{i}@example.com", 5, f"new{i}")
    for i in range(20):
        _commit(db, API, "dependabot[bot]@users.noreply.github.com", 5, f"bot{i}")
    html = _html(kweb)
    assert _bus_factor(html, "all-time") == "2"
    assert _bus_factor(html, "active") == "3"
    assert "fewest people who together wrote at least 50% of the commits" in html
    assert html.index("top 5 active (last 90 days)") < html.index("data-bus-factor")


def test_active_bus_factor_with_no_recent_commits_is_a_dash(db, kweb):
    db.execute("DELETE FROM commits WHERE _repo_id = ?", [API])
    _commit(db, API, "old@example.com", 500, "only")
    assert _bus_factor(_html(kweb), "active") == "-"


NOBODY = "No non-merge commits in this repository."


@pytest.mark.parametrize("query", ["", "top=10"])
def test_merge_only_repo_says_why_there_is_no_list(db, kweb, query):
    db.execute("DELETE FROM commits WHERE _repo_id = ?", [API])
    _commit(db, API, "merger@example.com", 5, "m1", parents=2)
    assert NOBODY in _html(kweb, query)


def test_a_repo_with_authors_has_no_merge_only_message(db, kweb):
    assert NOBODY not in _html(kweb)


def test_commit_history_link_is_named_as_the_page_is():
    template = Path(__file__).parent.parent / "src/templates/commit_history.html"
    source = template.read_text()
    assert re.search(r'href="/key-person/\{\{ repo_id \}\}"[^>]*>Key Person</a>', source)
    assert "Key Person Analysis" not in source


def test_repo_page_links_to_key_person_after_tenure(db, kweb):
    request = Request({"type": "http", "method": "GET", "path": f"/repo/{API}",
                       "headers": [], "query_string": b"", "app": kweb.app})
    html = kweb.repo(request, repo_id=API).body.decode()
    link = re.search(rf'href="/key-person/{API}"[^>]*>\s*Key person\s*</a', html)
    assert link and html.index(f'href="/tenure/{API}"') < link.start()
