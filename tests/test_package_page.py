"""kweb's package page, /dependencies/package/, by calling the handler."""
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


@pytest.fixture
def db(tmp_path, monkeypatch):
    return build(tmp_path, monkeypatch)


def _call(query, id=None):
    path = f"/dependencies/package/{id or ''}"
    request = Request({"type": "http", "method": "GET", "path": path, "headers": [],
                       "query_string": urlencode(query).encode(), "app": kweb2.app})
    return kweb2.dependencies_package(
        request, id=id, ecosystem=query.get("ecosystem"), name=query.get("name"),
        version=query.get("version"), download=query.get("download"))


def _html(name="express", ecosystem="npm", id=None, **query):
    return _call({"ecosystem": ecosystem, "name": name, **query}, id).body.decode()


def _text(fragment):
    return " ".join(re.sub(r"<[^>]+>", " ", fragment).split())


def _table(html, table_id):
    return html.split(f'id="{table_id}"')[1].split("</table>")[0]


def _add(db, *rows):
    db[KospexSchema.TBL_DEPENDENCY_DATA].insert_all(rows)


def _csv(query):
    response = _call({**query, "download": "true"})
    return response, list(csv.DictReader(io.StringIO(response.body.decode())))


def test_page_lists_versions_and_repositories(db):
    html = _html()
    assert "3 repos · 2 versions · 3 usages" in _text(html)
    assert "5.0.0" in _table(html, "versions_table")
    usage = _table(html, "usage_table")
    assert f'href="/dependencies/{A}?file_path=package.json"' in usage
    assert f'href="/repo/{A}"' in usage
    assert "current branch" in html


def test_scoped_name_round_trips_in_links(db):
    _add(db, dep(A, "package.json", "npm", "@types/node"))
    html = _html("@types/node")
    assert "name=%40types%2Fnode" in html and "@types/node" in _text(html)


def test_markup_in_name_and_path_is_escaped(db):
    _add(db, dep(A, "<img src=x>/package.json", "npm", "<img src=y>"))
    html = _html("<img src=y>")
    assert "<img src=x>" not in html and "<img src=y>" not in html
    assert "&lt;img src=x&gt;" in html


def test_not_found_is_200_with_the_warning(db):
    response = _call({"ecosystem": "npm", "name": "no-such-package"})
    text = _text(response.body.decode())
    assert response.status_code == 200
    assert "not found in this scope" in text
    assert "Not listed does not mean not exposed." in text
    assert 'href="/osi/"' in response.body.decode()


@pytest.mark.parametrize("query", [{}, {"ecosystem": "npm"}, {"ecosystem": "nope", "name": "x"},
                                   {"name": "express", "download": "true"}])
def test_missing_or_unknown_parameters_are_400(db, query):
    with pytest.raises(HTTPException) as error:
        _call(query)
    assert error.value.status_code == 400


def test_developer_scope_is_400(db):
    with pytest.raises(HTTPException) as error:
        _call({"ecosystem": "npm", "name": "express"}, id="YUBleGFtcGxlLmNvbQ==")
    assert error.value.status_code == 400


def test_unknown_repo_is_404(db):
    with pytest.raises(HTTPException) as error:
        _call({"ecosystem": "npm", "name": "express"}, id="github.com~acme~nope")
    assert error.value.status_code == 404


def test_not_found_offers_a_search_of_every_ecosystem(db):
    html = _html("typing_extensions")
    box = html.split('id="try_all_ecosystems"')[1].split("</div>")[0]
    assert "Package typing_extensions not found for ecosystem npm" in _text(box)
    assert "search all ecosystems" in _text(box)
    assert 'href="/dependencies/package/?name=typing_extensions"' in box


def test_found_package_has_no_search_offer(db):
    assert 'id="try_all_ecosystems"' not in _html()


def test_the_search_offer_escapes_the_name(db):
    html = _html("<img src=y>")
    assert "<img src=y>" not in html
    assert "name=%3Cimg+src%3Dy%3E" in html.split('id="try_all_ecosystems"')[1]


def test_name_alone_searches_every_ecosystem(db):
    _add(db, dep(B, "requirements.txt", "pypi", "express", "1.0"))
    response = _call({"name": "express"})
    html = response.body.decode()
    table = _table(html, "matches_table")
    assert "npm" in table and "pypi" in table and "cargo" not in table
    assert f'href="/dependencies/package/?ecosystem=npm&amp;name=express"' in table
    assert "2 ecosystems" in _text(html)
    # the repo count leads to the table of repositories using it
    npm_row = [r for r in table.split("<tr>") if "npm" in r][0]
    assert 'href="/dependencies/package/?ecosystem=npm&amp;name=express#where_used"' in npm_row
    assert ">3</a>" in npm_row


def test_name_alone_with_no_match_says_so(db):
    text = _text(_call({"name": "no-such-package"}).body.decode())
    assert "not found in any ecosystem" in text
    assert "Not listed does not mean not exposed." in text


def test_name_search_keeps_the_scope(db):
    html = _call({"name": "express"}, id=A).body.decode()
    assert f'href="/dependencies/package/{A}?ecosystem=npm&amp;name=express"' in html


def test_version_filter_narrows_the_table_but_not_the_header(db):
    html = _html(version="5.0.0")
    assert "3 repos · 2 versions · 3 usages" in _text(html)
    usage = _table(html, "usage_table")
    assert B in usage and A not in usage


def test_the_versions_table_shows_when_each_version_was_published(db):
    db.execute(f"UPDATE {KospexSchema.TBL_DEPENDENCY_DATA} SET published_at = ? "
               "WHERE package_name = 'express' AND resolved_version = '4.0.0'",
               ["2014-04-09T00:00:00Z"])
    versions = _table(_html(), "versions_table")
    assert "Published" in versions
    row4 = next(r for r in versions.split("<tr>") if "4.0.0" in r)
    row5 = next(r for r in versions.split("<tr>") if "5.0.0" in r)
    assert "2014-04-09" in row4 and "2014" not in row5


def test_a_selected_version_is_the_only_one_in_the_versions_table(db):
    assert "4.0.0" in _table(_html(), "versions_table")
    versions = _table(_html(version="5.0.0"), "versions_table")
    assert "5.0.0" in versions and "4.0.0" not in versions


def test_version_filter_matching_nothing_renders(db):
    html = _html(version="9.9.9")
    assert "<td" not in _table(html, "usage_table").split("<tbody")[1]
    response, rows = _csv({"ecosystem": "npm", "name": "express", "version": "9.9.9"})
    assert rows == [] and response.body.decode().startswith("repo_id,")


def test_unknown_advisories_say_unknown(db):
    row = [r for r in _table(_html(), "usage_table").split("<tr") if B in r][0]
    assert "Unknown" in row
    _, rows = _csv({"ecosystem": "npm", "name": "express"})
    assert {r["repo_id"]: r["advisories"] for r in rows}[B] == "unknown"


def test_first_party_rows_are_labelled(db):
    _add(db, dep(A, "package.json", "npm", "@acme/ui", "workspace:*", version_kind="workspace"))
    html = _html("@acme/ui")
    assert "0 repos · 0 versions · 0 usages" in _text(html)
    assert "1 first-party reference, not counted" in _text(html)
    assert "first party" in _table(html, "usage_table")


def test_csv_cells_are_spreadsheet_safe(db):
    _add(db, dep(A, "=cmd|x/package.json", "npm", "left-pad"))
    _, rows = _csv({"ecosystem": "npm", "name": "left-pad"})
    assert rows[0]["file_path"] == "'=cmd|x/package.json"
    assert list(rows[0]) == ["repo_id", "version_declared", "version", "known_from", "use",
                             "advisories", "repo_activity", "file_path", "package_name",
                             "first_party"]


def test_csv_filename_is_fixed(db):
    response, _ = _csv({"ecosystem": "npm", "name": "express"})
    assert response.headers["content-disposition"] == "attachment; filename=package_usage.csv"


def test_dependencies_page_links_names(db):
    request = Request({"type": "http", "method": "GET", "path": f"/dependencies/{B}",
                       "headers": [], "query_string": b"", "app": kweb2.app})
    html = kweb2.dependencies(request, id=B, file_path=None).body.decode()
    base = f"/dependencies/package/{B}?"
    assert f'href="{base}ecosystem=npm&amp;name=express"' in html
    # The alias row links to the package it installs
    assert f'href="{base}ecosystem=npm&amp;name=react"' in html
    assert "name=react-17" not in html


def test_package_route_is_declared_before_the_scope_route():
    paths = [getattr(r, "path", None) for r in kweb2.app.routes]
    assert paths.index("/dependencies/package/{id}") < paths.index("/dependencies/{id}")
    assert paths.index("/dependencies/package/") < paths.index("/dependencies/{id}")


ALIAS_NOTE = "may be listed under the alias name"


@pytest.mark.parametrize("name", ["express", "no-such-package"])
def test_npm_pages_state_the_lockfile_alias_limit(db, name):
    assert ALIAS_NOTE in _text(_html(name))


def test_other_ecosystems_do_not_mention_aliases(db):
    assert ALIAS_NOTE not in _text(_html("requests", "pypi"))


def test_a_lockfile_alias_row_stays_under_the_alias_name(db):
    # Pins the known limit: lockfile rows don't record the alias target.
    _add(db, dep(A, "yarn.lock", "npm", "react-is-18", "18.3.1"))
    assert "1 repo · 1 version · 1 usage" in _text(_html("react-is-18"))
    assert "not found in this scope" in _text(_html("react-is"))


def test_version_table_says_a_range_counts_as_its_lowest(db):
    assert "for a range, the lowest version it allows" in _text(_html())


def _where_used(html):
    return html.split('id="where_used"')[1].split('id="usage_table"')[0]


def test_where_it_is_used_names_the_package_and_ecosystem(db):
    assert "Package express in npm" in _text(_where_used(_html()))


def test_a_repository_page_links_to_its_organisation_and_every_repository(db):
    section = _where_used(_html(id=A, version="4.0.0"))
    assert 'href="/dependencies/package/github.com~acme?ecosystem=npm&amp;name=express&amp;version=4.0.0#where_used"' in section
    assert "Show usage in this organisation" in section
    assert 'href="/dependencies/package/?ecosystem=npm&amp;name=express&amp;version=4.0.0#where_used"' in section
    assert "Show all usage across synced repositories" in section


def test_an_organisation_page_links_only_to_every_repository(db):
    section = _where_used(_html(id="github.com~acme"))
    assert "Show usage in this organisation" not in section
    assert "Show all usage across synced repositories" in section


def test_the_whole_estate_has_no_wider_links(db):
    assert 'id="wider_usage"' not in _html()


def test_a_found_package_offers_jumps_to_its_versions_and_where_it_is_used(db):
    html = _html()
    jump = _text(html.split('id="jump_links"')[1].split("</p>")[0].split(">", 1)[1])
    assert jump.startswith("Jump to") and "Versions in use" in jump and "Where it is used" in jump
    assert 'href="#versions_in_use"' in html and 'id="versions_in_use"' in html
    assert 'href="#where_used"' in html and 'id="where_used"' in html
    # The jump sits in the top box, before the versions table
    assert html.index('id="jump_links"') < html.index('id="versions_table"')


def test_a_package_that_is_not_found_has_nothing_to_jump_to(db):
    assert 'id="jump_links"' not in _html("typing_extensions")
    assert 'id="jump_links"' not in _html("nope-not-here")


def test_the_lookup_line_says_what_was_looked_up_and_gives_the_range(db):
    line = _text(_html().split('id="last_checked"')[1].split("</p>")[0])
    assert "Advisories for this package's uses in this scope were looked up on deps.dev" in line
    assert "(oldest)" in line and "(newest)" in line
