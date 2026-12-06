"""The Present column on /repos/ and the list of people behind each number.

Present: authors of non-merge commits, bots excluded, who committed to any
synced repo in the last 365 days. The rules are those of /orphans/.
"""
import re
from datetime import datetime
from html.parser import HTMLParser

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import kospex.orphans
from kospex_query import KospexQuery
from test_repos_page_stats import NOW, REPOS, _when, db, kweb  # noqa: F401 (fixtures)

API = "github.com~acme~api"
OLD = "github.com~acme~old"
BOTS = "github.com~acme~bots"
LEGACY = "github.com~acme~legacy"


class _FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """kospex.orphans counts days from the day the commit dates were built."""
    monkeypatch.setattr(kospex.orphans, "datetime", _FixedClock)


def _commit(db, repo_id, email, days_ago, hash, parents=1):
    server, owner, repo = repo_id.split("~")
    db["commits"].insert({
        "hash": hash, "_repo_id": repo_id, "_git_server": server,
        "_git_owner": owner, "_git_repo": repo, "author_email": email,
        "committer_email": email, "author_when": _when(days_ago),
        # kospex's merge: more than one parent and no file changes of its own
        "committer_when": _when(days_ago), "parents": parents,
        "_files": 0 if parents > 1 else 1})


@pytest.fixture
def estate(db):
    """Adds legacy (authors gone from it, one still around), old and bots."""
    for repo_id in (OLD, BOTS, LEGACY):
        server, owner, repo = repo_id.split("~")
        db["repos"].insert({"_repo_id": repo_id, "_git_server": server,
                            "_git_owner": owner, "_git_repo": repo})
    # legacy: new@ is recent in svc (another org); slow@ was last seen 200 days ago
    _commit(db, LEGACY, "new@example.com", 500, "l1")
    _commit(db, LEGACY, "slow@example.com", 600, "l2")
    _commit(db, API, "slow@example.com", 200, "l3")
    _commit(db, LEGACY, "merger@example.com", 500, "l4", parents=2)
    _commit(db, API, "merger@example.com", 3, "l5")
    _commit(db, OLD, "gone@example.com", 900, "o1")
    _commit(db, BOTS, "dependabot[bot]@users.noreply.github.com", 3, "b1")
    kq = KospexQuery(kospex_db=db)
    for repo_id in (*REPOS, OLD, BOTS, LEGACY):
        kq.update_developer_stats(repo_id)
    return db


def _request(kweb, path, query=""):
    return Request({"type": "http", "method": "GET", "path": path,
                    "headers": [], "query_string": query.encode(), "app": kweb.app})


def _repos(kweb, query="", id=None):
    return kweb.repos(_request(kweb, "/repos/", query), id=id)


def _people(kweb, repo_id):
    return kweb.present_developers(
        _request(kweb, f"/developers/present/{repo_id}"), repo_id=repo_id)


def test_each_repo_has_its_present_count_and_state(estate, kweb):
    rows = {r["_repo_id"]: r for r in _repos(kweb, id="github.com~acme").context["data"]}
    # new@ and slow@, who are present elsewhere; merger@ only merged into legacy
    assert (rows[LEGACY]["present"], rows[LEGACY]["presence"]) == (2, "Knowledge")
    assert (rows[OLD]["present"], rows[OLD]["presence"]) == (0, "Orphaned")
    assert (rows[BOTS]["present"], rows[BOTS]["presence"]) == (0, "No authors")


def test_the_column_links_numbers_and_flags_the_rest(estate, kweb):
    html = _repos(kweb).body.decode()
    assert ">Present</th>" in html
    assert re.search(rf'href="/developers/present/{LEGACY}"[^>]*>2</a>', html)
    for label in ("Orphaned", "No authors"):
        assert re.search(rf"bg-yellow-100 text-yellow-800\">{label}</span>", html), label
    assert f"/developers/present/{OLD}" not in html


def test_the_column_shows_with_a_status_open(estate, kweb):
    rows = _repos(kweb, "status=unmaintained").context["data"]
    assert {r["_repo_id"]: r["present"] for r in rows} == {OLD: 0, LEGACY: 2}


def test_the_list_is_the_people_behind_the_number(estate, kweb):
    response = _people(kweb, LEGACY)
    people = response.context["people"]
    assert [(p["email"], p["days"], p["status"]) for p in people] == [
        ("new@example.com", 1, "active"), ("slow@example.com", 200, "stale")]
    html = response.body.decode()
    assert "recent" not in html.lower()
    assert 'href="/developers/?author_email=slow%40example.com"' in html
    assert 'aria-label="Breadcrumb"' in html and "Present authors" in html


def test_status_is_the_first_column_with_each_authors_pill(estate, kweb):
    html = _people(kweb, LEGACY).body.decode()
    headings = re.findall(r"<th [^>]*>([^<]*)</th>", html)
    assert headings == ["Status", "Author", "Last commit anywhere (days)"]
    rows = re.findall(r"<tr class=\"hover:bg-gray-50\">(.*?)</tr>", html, re.S)
    first = [re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[0] for row in rows]
    assert 'bg-green-100 text-green-800">Active</span>' in first[0]
    assert 'bg-orange-100 text-orange-800">Stale</span>' in first[1]


@pytest.mark.parametrize("repo_id, name, colour", [
    (LEGACY, "Dormant", "bg-gray-100 text-gray-800"),
    (API, "Active", "bg-green-100 text-green-800"),
])
def test_the_repos_status_is_shown_under_the_heading(estate, kweb, repo_id, name, colour):
    response = _people(kweb, repo_id)
    # The same status as the repo's row on /repos/
    rows = {r["_repo_id"]: r for r in _repos(kweb).context["data"]}
    assert response.context["repo_status"] == rows[repo_id]["status"].lower()
    above = response.body.decode().split("<table")[0]
    assert re.search(rf'data-repo-status>.*?{colour}">{name}</span>', above, re.S)


class _Columns(HTMLParser):
    """The number of cells in each table row, as a browser would count them."""

    def __init__(self):
        super().__init__()
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append(0)
        elif tag in ("th", "td") and self.rows:
            self.rows[-1] += 1


@pytest.mark.parametrize("page", ["present", "repos", "orphans"])
def test_every_row_has_as_many_cells_as_the_header(estate, kweb, page):
    # DataTables refuses a table whose rows and header differ
    response = {
        "present": lambda: _people(kweb, LEGACY),
        "repos": lambda: _repos(kweb),
        "orphans": lambda: kweb.orphans(_request(kweb, "/orphans/"), id=None),
    }[page]()
    parser = _Columns()
    parser.feed(response.body.decode())
    assert len(parser.rows) > 1, "a header and at least one row"
    assert len(set(parser.rows)) == 1, parser.rows


def test_every_number_matches_its_list(estate, kweb):
    for row in _repos(kweb).context["data"]:
        listed = _people(kweb, row["_repo_id"]).context["people"]
        assert len(listed) == row["present"], row["_repo_id"]


def test_an_orphaned_repo_lists_nobody(estate, kweb):
    assert "No present authors" in _people(kweb, OLD).body.decode()


def test_an_unknown_repo_is_a_404(estate, kweb):
    for repo_id in ("github.com~acme~nope", "github.com~acme", "nope"):
        with pytest.raises(HTTPException) as caught:
            _people(kweb, repo_id)
        assert caught.value.status_code == 404, repo_id


def test_orphans_page_calls_the_90_day_figure_recent(estate, kweb):
    html = kweb.orphans(_request(kweb, "/orphans/"), id=None).body.decode()
    assert ">Recent</th>" in html and ">Active</th>" not in html
