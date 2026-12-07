"""kweb's package search page, /dependencies/search/, by calling the handler."""
import re
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import kospex_schema as KospexSchema
import kweb2
from kospex import package_summary as ps
from package_fixtures import A, B, build, dep


@pytest.fixture
def db(tmp_path, monkeypatch):
    """The page caches per scope, and the cache outlives a test's database."""
    kweb2.request_cache.clear()
    yield build(tmp_path, monkeypatch)
    kweb2.request_cache.clear()


def _html(id=None, q=None):
    path = f"/dependencies/search/{id or ''}"
    request = Request({"type": "http", "method": "GET", "path": path, "headers": [],
                       "query_string": urlencode({"q": q} if q else {}).encode(),
                       "app": kweb2.app})
    return kweb2.dependencies_search(request, id=id, q=q).body.decode()


def _text(fragment):
    return " ".join(re.sub(r"<[^>]+>", " ", fragment).split())


def _results(html):
    return html.split('id="search_results"')[1].split("</table>")[0]


def test_matches_link_to_the_package_page(db):
    html = _html(q="expre")
    assert 'href="/dependencies/package/?ecosystem=npm&amp;name=express"' in _results(html)
    assert "1 package matches" in _text(html)


def test_a_match_is_found_across_ecosystems_and_spellings(db):
    results = _text(_results(_html(q="typing_ext")))
    assert "pypi" in results and "typing_extensions" in results


def test_no_match_says_so_and_still_warns_about_unread_files(db):
    html = _html(q="zzz-none")
    assert "No packages match" in _text(html)
    assert 'id="unread_files"' in html


def test_no_text_asks_for_some(db):
    html = _html()
    assert "Type part of a package name" in _text(html)
    assert 'id="search_results"' not in html


@pytest.mark.parametrize("q", ["<img src=x onerror=alert(1)>", '"><script>alert(1)</script>'])
def test_search_text_is_escaped(db, q):
    html = _html(q=q)
    assert q not in html
    assert "<img src=x" not in html and "<script>alert(1)" not in html


def test_a_package_name_with_markup_is_escaped_and_url_encoded(db):
    db[KospexSchema.TBL_DEPENDENCY_DATA].insert_all(
        [dep(A, "package.json", "npm", "<b>x&y/z", "1.0.0")])
    kweb2.request_cache.clear()
    html = _html(q="x&y")
    assert "<b>x&y/z" not in html
    assert "name=%3Cb%3Ex%26y%2Fz" in html


def test_a_scope_searches_inside_itself_and_offers_every_repository(db):
    html = _html(A, q="express")
    assert "acme/a" in _text(html)
    assert f'action="/dependencies/search/{A}"' in html
    assert 'id="search_everywhere" href="/dependencies/search/?q=express"' in html
    assert 'id="search_everywhere"' not in _html(q="express")


def test_the_search_links_back_to_the_summary(db):
    assert f'href="/dependencies/summary/{B}"' in _html(B, q="x")


def test_developer_scope_is_400(db):
    with pytest.raises(HTTPException) as error:
        _html("YUBleGFtcGxlLmNvbQ==", q="x")
    assert error.value.status_code == 400


def test_unknown_repo_is_404(db):
    with pytest.raises(HTTPException) as error:
        _html("github.com~acme~nope", q="x")
    assert error.value.status_code == 404


def test_search_url_encodes_and_drops_empty_options():
    assert ps.search_url(None) == "/dependencies/search/"
    assert ps.search_url("github.com~acme", q="a&b/c") == \
        "/dependencies/search/github.com~acme?q=a%26b%2Fc"


def test_search_route_is_declared_before_the_scope_route():
    paths = [getattr(r, "path", None) for r in kweb2.app.routes]
    assert paths.index("/dependencies/search/{id}") < paths.index("/dependencies/{id}")
    assert paths.index("/dependencies/search/") < paths.index("/dependencies/{id}")
