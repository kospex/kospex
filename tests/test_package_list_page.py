"""The package list for one ecosystem, /dependencies/summary/{scope}?ecosystem=,
by calling the handler."""
import csv
import io
import re
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import kospex_schema as KospexSchema
import kweb2
from package_fixtures import A, B, build, dep

HEADINGS = "ecosystem,package,use,repos,versions,usages"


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
        request, id=id, by=query.get("by", "repos"), transitive=query.get("transitive"),
        ecosystem=query.get("ecosystem"), q=query.get("q"), sort=query.get("sort"),
        order=query.get("order"), page=query.get("page", 1), download=query.get("download"))


def _html(id=None, **query):
    return _call(id, **query).body.decode()


def _text(fragment):
    return " ".join(re.sub(r"<[^>]+>", " ", fragment).split())


def _table(html):
    return html.split('id="package_list"')[1].split("</table>")[0]


def _names(html):
    return re.findall(r'/dependencies/package/[^"]*name=([^"&]+)', _table(html))


def _add(db, *rows):
    db[KospexSchema.TBL_DEPENDENCY_DATA].insert_all(rows)
    kweb2.request_cache.clear()


def _many(db, count=250):
    _add(db, *[dep(A, "package.json", "npm", f"pkg-{n:03}") for n in range(count)])


def _csv(**query):
    response = _call(download="true", **query)
    return response, list(csv.DictReader(io.StringIO(response.body.decode())))


def _href(html, element_id):
    tag = re.search(rf'<a [^>]*id="{element_id}"[^>]*>', html).group(0)
    return re.search(r'href="([^"]+)"', tag).group(1)


def test_the_list_names_the_ecosystem_the_view_and_the_counts(db):
    text = _text(_html(ecosystem="npm"))
    assert "npm packages" in text
    assert "4 of 4 packages are declared directly" in text
    assert "All 4 packages, including transitive" in _text(_html(ecosystem="npm", transitive="1"))


def test_the_list_links_each_package_to_its_package_page(db):
    assert 'href="/dependencies/package/?ecosystem=npm&amp;name=express"' in _table(_html(ecosystem="npm"))


def test_include_transitive_adds_the_only_transitive_packages(db):
    _add(db, dep(A, "package-lock.json", "npm", "only-transitive", package_use="transitive"))
    assert "only-transitive" not in _table(_html(ecosystem="npm"))
    every = _html(ecosystem="npm", transitive="1")
    assert "only-transitive" in _table(every)
    assert "only transitive" in _text(_table(every))
    assert "5 of 5" not in _text(_html(ecosystem="npm"))
    assert "4 of 5 packages are declared directly" in _text(_html(ecosystem="npm"))


def test_the_filter_keeps_the_view_and_sort_and_returns_to_page_1(db):
    html = _html(ecosystem="npm", sort="name", order="desc", transitive="1", page=3)
    form = html.split('<form method="get"')[1].split("</form>")[0]
    for name, value in (("ecosystem", "npm"), ("sort", "name"), ("order", "desc"), ("transitive", "1")):
        assert f'name="{name}" value="{value}"' in form
    assert 'name="page"' not in form


def test_header_links_toggle_the_order_and_return_to_page_1(db):
    html = _html(ecosystem="npm", sort="repos", page=2)
    repos = _href(html, "sort_repos")
    assert "sort=repos" in repos and "order=asc" in repos and "page=" not in repos
    name = _href(html, "sort_name")
    assert "sort=name" in name and "order=" not in name and "page=" not in name
    asc = _html(ecosystem="npm", sort="name")
    assert "order=desc" in _href(asc, "sort_name")


def test_paging_shows_100_a_page_and_links_between_pages(db):
    _many(db)
    first = _html(ecosystem="npm")
    assert "Showing 1 to 100 of 254" in _text(first)
    assert len(_names(first)) == 100
    assert "page=2" in _href(first, "next_page") and 'id="previous_page"' not in first
    last = _html(ecosystem="npm", page=3)
    assert "Showing 201 to 254" in _text(last)
    assert len(_names(last)) == 54
    assert 'id="next_page"' not in last and "page=2" in _href(last, "previous_page")


def test_a_page_past_the_last_shows_the_last(db):
    _many(db)
    assert "Showing 201 to 254" in _text(_html(ecosystem="npm", page=9))


@pytest.mark.parametrize("query", [{"sort": "nope"}, {"order": "sideways"}, {"page": 0},
                                   {"page": -1}, {"page": "abc"}])
def test_bad_options_are_400(db, query):
    with pytest.raises(HTTPException) as error:
        _call(ecosystem="npm", **query)
    assert error.value.status_code == 400


def test_an_unknown_ecosystem_is_400(db):
    with pytest.raises(HTTPException) as error:
        _call(ecosystem="nope")
    assert error.value.status_code == 400


def test_a_download_needs_an_ecosystem(db):
    with pytest.raises(HTTPException) as error:
        _call(download="true")
    assert error.value.status_code == 400


def test_an_ecosystem_with_no_packages_in_scope_is_200_with_a_message(db):
    html = _html(ecosystem="nuget")
    assert 'id="no_packages"' in html and 'id="package_list"' not in html


def test_markup_in_a_package_name_and_the_filter_is_escaped(db):
    _add(db, dep(A, "package.json", "npm", "<b>x&y/z", "1.0.0"))
    html = _html(ecosystem="npm", q="<img src=x onerror=alert(1)>")
    assert "<img src=x" not in html
    listed = _html(ecosystem="npm", q="x&y")
    assert "<b>x&y/z" not in listed and "name=%3Cb%3Ex%26y%2Fz" in listed


def test_the_unread_files_warning_is_shown(db):
    assert 'id="unread_files"' in _html(ecosystem="npm")


def test_the_download_says_it_is_the_whole_filtered_list(db):
    note = _text(_html(ecosystem="npm").split('id="csv_note"')[1].split("</p>")[0].split(">", 1)[1])
    assert "every package in the current view and filter, not just the page shown" in note


def test_csv_is_the_whole_filtered_sorted_list_not_the_page(db):
    _many(db)
    page = _html(ecosystem="npm", q="pkg-")
    assert len(_names(page)) == 100
    _, rows = _csv(ecosystem="npm", q="pkg-", sort="name")
    assert len(rows) == 250
    assert [r["package"] for r in rows] == sorted(r["package"] for r in rows)
    assert rows[0]["ecosystem"] == "npm" and rows[0]["use"] == "direct"


def test_csv_cells_are_spreadsheet_safe(db):
    _add(db, dep(A, "package.json", "npm", "=cmd|x"))
    _, rows = _csv(ecosystem="npm")
    assert "'=cmd|x" in {r["package"] for r in rows}


def test_csv_of_an_empty_list_is_headings_only(db):
    response, rows = _csv(ecosystem="nuget")
    assert rows == [] and response.body.decode().splitlines() == [HEADINGS]


def test_csv_filename_is_fixed_from_the_ecosystem(db):
    response, _ = _csv(ecosystem="npm")
    assert response.headers["content-disposition"] == "attachment; filename=packages_npm.csv"


def test_the_summary_links_each_ecosystem_to_its_list(db):
    html = _html()
    totals = html.split('id="totals_table"')[1].split("</table>")[0]
    assert 'href="/dependencies/summary/?ecosystem=npm"' in totals
    assert _href(html, "see_all_npm") == "/dependencies/summary/?ecosystem=npm"
    assert "See all 4 npm packages" in _text(html.split('id="see_all_npm"')[1].split("</a>")[0])


def test_the_scope_is_kept_in_the_links(db):
    assert f'href="/dependencies/summary/{A}?ecosystem=npm"' in _html(A)


def test_a_developer_scope_is_400_and_an_unknown_repo_is_404(db):
    with pytest.raises(HTTPException) as error:
        _call("YUBleGFtcGxlLmNvbQ==", ecosystem="npm")
    assert error.value.status_code == 400
    with pytest.raises(HTTPException) as error:
        _call("github.com~acme~nope", ecosystem="npm")
    assert error.value.status_code == 404
