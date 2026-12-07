"""kweb's package summary page, /dependencies/summary/, by calling the handler."""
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


def _call(id=None, **query):
    path = f"/dependencies/summary/{id or ''}"
    request = Request({"type": "http", "method": "GET", "path": path, "headers": [],
                       "query_string": urlencode(query).encode(), "app": kweb2.app})
    return kweb2.dependencies_summary(
        request, id=id, q=query.get("q"), by=query.get("by", "repos"),
        transitive=query.get("transitive"))


def _html(id=None, **query):
    return _call(id, **query).body.decode()


def _text(fragment):
    return " ".join(re.sub(r"<[^>]+>", " ", fragment).split())


def _section(html, element_id):
    return html.split(f'id="{element_id}"')[1].split("</table>")[0]


def _add(db, *rows):
    db[KospexSchema.TBL_DEPENDENCY_DATA].insert_all(rows)
    kweb2.request_cache.clear()


def test_totals_say_how_many_packages_and_versions(db):
    text = _text(_html())
    # npm: react (and its alias), requests, lodash, express. pypi: typing-extensions, requests
    assert "consumes 6 packages" in text
    assert "package versions" in text


def test_the_totals_table_has_a_row_per_ecosystem(db):
    table = _text(_section(_html(), "totals_table"))
    assert "npm 4 " in table and "pypi 2 " in table


def test_an_ecosystem_with_no_transitive_data_says_not_recorded(db):
    assert "not recorded" in _text(_section(_html(), "totals_table"))


def test_partial_transitive_data_says_how_many_repositories(db):
    _add(db, dep(A, "package-lock.json", "npm", "express", package_use="transitive"))
    assert "1 of 3 repos" in _text(_section(_html(), "totals_table"))


def test_first_party_references_are_a_note_not_a_package(db):
    _add(db, dep(A, "package.json", "npm", "app", "workspace:*", version_kind="workspace",
                 resolved_version="workspace:*"))
    html = _html()
    assert "consumes 6 packages" in _text(html)
    assert "1 first-party reference" in _text(html)


def test_the_unread_files_warning_is_shown(db):
    assert 'id="unread_files"' in _html()


def test_direct_means_declared_in_a_manifest(db):
    assert "declared in a manifest" in _text(_html())


def test_top_20_is_per_ecosystem_and_direct_only_by_default(db):
    _add(db, dep(A, "package-lock.json", "npm", "only-transitive", package_use="transitive"))
    html = _html()
    assert 'id="top_npm"' in html and 'id="top_pypi"' in html
    assert "express" in _section(html, "top_npm")
    assert "only-transitive" not in _section(html, "top_npm")
    assert "only-transitive" in _section(_html(transitive="1"), "top_npm")


def test_a_search_replaces_the_top_20_and_can_be_cleared(db):
    """The top 20 ignores the search text, so beside results it reads as matches."""
    searching = _html(q="expre")
    assert 'id="top_npm"' not in searching
    assert 'id="clear_search" href="/dependencies/summary/"' in searching
    assert 'id="top_npm"' in _html()
    assert 'id="clear_search"' not in _html()


def test_clearing_a_search_keeps_the_other_options(db):
    link = re.search(r'id="clear_search" href="([^"]+)"', _html(A, q="x", by="versions", transitive="1"))
    assert link.group(1) == f"/dependencies/summary/{A}?by=versions&amp;transitive=1"


def test_the_options_keep_each_other(db):
    html = _html(by="versions")
    toggle = re.search(r'id="toggle_transitive"[^>]*href="([^"]+)"|href="([^"]+)"[^>]*id="toggle_transitive"', html)
    href = next(g for g in toggle.groups() if g)
    assert "by=versions" in href and "transitive=1" in href
    html = _html(transitive="1")
    href = re.search(r'<a [^>]*id="sort_versions"[^>]*>', html).group(0)
    assert "by=versions" in href and "transitive=1" in href


def test_by_versions_orders_the_top_20_by_versions(db):
    top = _section(_html(by="versions"), "top_npm")
    assert top.index("express") < top.index("lodash")      # express has two versions


def test_search_lists_matches_that_link_to_the_package_page(db):
    html = _html(q="expre")
    results = _section(html, "search_results")
    assert 'href="/dependencies/package/?ecosystem=npm&amp;name=express"' in results
    assert "1 package matches" in _text(html)


def test_search_with_no_match_says_so(db):
    assert "No packages match" in _text(_html(q="zzz-none"))


@pytest.mark.parametrize("q", ["<img src=x onerror=alert(1)>", "100%", '"><script>alert(1)</script>'])
def test_search_text_is_escaped(db, q):
    html = _html(q=q)
    assert q not in html or q == "100%"
    assert "<img src=x" not in html and "<script>alert(1)" not in html


def test_a_package_name_with_markup_is_escaped_and_url_encoded(db):
    _add(db, dep(A, "package.json", "npm", "<b>x&y/z", "1.0.0"))
    html = _html(q="x&y")
    assert "<b>x&y/z" not in html
    assert "name=%3Cb%3Ex%26y%2Fz" in html


def test_a_scope_names_itself_in_the_heading(db):
    assert "acme/a consumes" in _text(_html(A))


def test_an_empty_scope_renders(db):
    db.execute(f"DELETE FROM {KospexSchema.TBL_DEPENDENCY_DATA}")
    kweb2.request_cache.clear()
    assert "consumes 0 packages" in _text(_html(B))


def test_bad_sort_is_400(db):
    with pytest.raises(HTTPException) as error:
        _call(by="nope")
    assert error.value.status_code == 400


def test_developer_scope_is_400(db):
    with pytest.raises(HTTPException) as error:
        _call("YUBleGFtcGxlLmNvbQ==")
    assert error.value.status_code == 400


def test_unknown_repo_is_404(db):
    with pytest.raises(HTTPException) as error:
        _call("github.com~acme~nope")
    assert error.value.status_code == 404


def test_summary_url_encodes_and_drops_empty_options():
    assert ps.summary_url(None) == "/dependencies/summary/"
    assert ps.summary_url("github.com~acme", by="versions", transitive="1", q="") == \
        "/dependencies/summary/github.com~acme?by=versions&transitive=1"
    assert ps.summary_url(None, q="a&b/c") == "/dependencies/summary/?q=a%26b%2Fc"


def test_summary_route_is_declared_before_the_scope_route():
    paths = [getattr(r, "path", None) for r in kweb2.app.routes]
    assert paths.index("/dependencies/summary/{id}") < paths.index("/dependencies/{id}")
    assert paths.index("/dependencies/summary/") < paths.index("/dependencies/{id}")


def test_dependencies_page_links_to_the_summary(db):
    request = Request({"type": "http", "method": "GET", "path": f"/dependencies/{B}",
                       "headers": [], "query_string": b"", "app": kweb2.app})
    html = kweb2.dependencies(request, id=B, file_path=None).body.decode()
    assert f'href="/dependencies/summary/{B}"' in html
