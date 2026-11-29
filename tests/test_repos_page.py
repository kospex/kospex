"""The /repos/ route: scopes, status circles and filter, names and the developer line.

The fixture DB: api and svc are active, web is aging. There are 3 active and 1
dormant developers; in github.com~acme, 2 active and 1 dormant.
"""
import base64

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from test_repos_page_stats import REPOS, _when, db, kweb  # noqa: F401 (fixtures)


def _request(kweb, path, query=""):
    return Request({"type": "http", "method": "GET", "path": path,
                    "headers": [], "query_string": query.encode(), "app": kweb.app})


def _get(kweb, query="", id=None):
    return kweb.repos(_request(kweb, "/repos/", query), id=id)


def _html(kweb, query="", id=None):
    return _get(kweb, query, id).body.decode()


def test_no_status_lists_everything_with_nothing_marked(kweb):
    for query in ("", "status=all"):
        response = _get(kweb, query)
        context = response.context
        assert {r["_repo_id"] for r in context["data"]} == set(REPOS)
        assert context["status"] is None and context["total"] == 3
        assert not any(c["current"] for c in context["circles"])
        assert "data-status-title" not in response.body.decode()
        assert "3 repositories" in response.body.decode()


def test_a_status_filters_the_rows_but_not_the_circles(kweb):
    response = _get(kweb, "status=Aging")
    assert [r["_repo_id"] for r in response.context["data"]] == ["github.com~acme~web"]
    assert [(c["count"], c["url"], c["current"]) for c in response.context["circles"]] == [
        (2, "/repos/?status=active", False), (1, "/repos/?status=aging", True),
        (0, "/repos/?status=stale", False), (0, "/repos/?status=unmaintained", False)]
    html = response.body.decode()
    assert "data-status-title" in html and "Aging: 1" in html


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
    response = _get(kweb, id="github.com~acme")
    line = response.context["dev_counts"]
    assert [(d["count"], d["name"], d["url"]) for d in line] == [
        (2, "active", "/developers/github.com~acme?status=active"),
        (0, "aging", "/developers/github.com~acme?status=aging"),
        (0, "stale", "/developers/github.com~acme?status=stale"),
        (1, "dormant", "/developers/github.com~acme?status=unmaintained")]
    html = response.body.decode()
    assert 'href="/developers/github.com~acme?status=unmaintained"' in html
    assert "Developer Status" not in html and "Repo Maintenance Status" not in html


@pytest.mark.parametrize("query, id, counts", [
    # web is the aging repo. Its one developer committed 10 days ago in api,
    # so they are active, though they are not active in web.
    ("status=aging", None, [1, 0, 0, 0]),
    ("status=aging", "github.com~acme", [1, 0, 0, 0]),
    ("status=active", None, [3, 0, 0, 1]),
    ("status=stale", None, [0, 0, 0, 0]),
])
def test_a_status_list_counts_the_developers_of_those_repos(kweb, query, id, counts):
    response = _get(kweb, query, id)
    line = response.context["dev_counts"]
    assert [d["count"] for d in line] == counts
    # Plain text: /developers/ can't list the developers of a repo status
    assert [d["url"] for d in line] == [None] * 4
    html = response.body.decode()
    assert "Developers of these repos" in html
    assert "latest commit in any repo" in html


def test_a_scoped_status_list_says_where_anywhere_is(kweb):
    html = _html(kweb, "status=aging", "github.com~acme")
    assert "latest commit in any repo in acme" in html
    assert "/developers/github.com~acme?status=" not in html


@pytest.mark.parametrize("query", ["", "status=active"])
def test_each_developer_figure_has_its_status_colour(kweb, query):
    html = _html(kweb, query)
    line = html.split("data-developer-line>")[1].split("</p>")[0]
    for colour in ("bg-green-500", "bg-yellow-400", "bg-orange-400", "bg-gray-300"):
        assert line.count(colour) == 1, colour


@pytest.mark.parametrize("id, names", [
    (None, {"acme/api", "acme/web", "beta/sub/svc"}),
    ("github.com", {"acme/api", "acme/web"}),
    ("github.com~acme", {"api", "web"}),
])
def test_names_carry_the_org_outside_an_org(kweb, id, names):
    assert {r["name"] for r in _get(kweb, id=id).context["data"]} == names


def test_a_repo_with_no_org_is_named_alone(db, kweb):
    repo = {"_repo_id": "go.example.com~~tool", "_git_server": "go.example.com",
            "_git_owner": "", "_git_repo": "tool"}
    db["repos"].insert(repo)
    db["commits"].insert({
        **repo, "hash": "noorg", "author_email": "dev@example.com",
        "committer_email": "dev@example.com", "author_when": _when(1),
        "committer_when": _when(1), "parents": 1, "_files": 1})
    assert "tool" in {r["name"] for r in _get(kweb).context["data"]}


@pytest.mark.parametrize("query, id", [
    ("", "github.com~acme~api"),
    ("repo_id=github.com~acme~api", None),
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
    assert 'aria-label="Breadcrumb"' in _html(kweb, id="github.com")
    assert 'aria-label="Breadcrumb"' in _html(kweb, id="github.com~acme")
    assert 'aria-label="Breadcrumb"' not in _html(kweb)


@pytest.mark.parametrize("id, base", [
    (None, "/repos/"),
    ("github.com", "/repos/github.com"),
    ("github.com~acme", "/repos/github.com~acme"),
    ("github.com~acme~api", "/repos/github.com~acme~api"),
])
def test_summary_repo_circles_link_to_each_list(kweb, id, base):
    response = kweb.summary(_request(kweb, "/summary/"), id=id)
    assert response.context["repo_url"] == base
    assert [c["url"] for c in response.context["repo_circles"]] == [
        f"{base}?status={s}" for s in ("active", "aging", "stale", "unmaintained")]
    assert f'href="{base}?status=aging"' in response.body.decode()


@pytest.mark.parametrize("id", [None, "github.com~acme"])
def test_a_summary_repo_circle_opens_a_list_of_the_size_it_shows(kweb, id):
    summary = kweb.summary(_request(kweb, "/summary/"), id=id)
    for circle in summary.context["repo_circles"]:
        query = circle["url"].split("?", 1)[1]
        assert len(_get(kweb, query, id).context["data"]) == circle["count"], query


def test_an_empty_db_renders(db, kweb):
    for table in ("commits", "repos", "developer_stats"):
        db.execute(f"DELETE FROM {table}")
    db.conn.commit()
    response = _get(kweb)
    assert response.status_code == 200
    assert [c["count"] for c in response.context["circles"]] == [0, 0, 0, 0]
    assert "No repositories." in response.body.decode()
