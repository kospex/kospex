"""A repository's dependencies page warns when its last sync is old: the commit,
file and dependency data it shows is only as current as that sync."""
from datetime import datetime, timedelta, timezone

import pytest
from starlette.requests import Request

import kospex_schema as KospexSchema
import kospex_web as KospexWeb
import kweb2
from package_fixtures import A, build

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _ago(**delta):
    return (NOW - timedelta(**delta)).isoformat()


@pytest.mark.parametrize("last_sync, stale", [
    (_ago(hours=47), False),
    (_ago(days=2, hours=1), True),
    ("2026-12-05T22:00:00+11:00", False),   # offsets are honoured: 11:00 UTC the day before
    ("2026-12-01T00:00:00Z", True),
    (None, True),
    ("", True),
    ("not a date", True)])
def test_a_sync_older_than_the_dependency_period_is_stale(last_sync, stale):
    info = KospexWeb.repo_sync_freshness({"last_sync": last_sync}, now=NOW)
    assert info["stale"] is stale
    assert info["max_age_days"] == 2 == KospexWeb.DEPENDENCY_MAX_AGE_DAYS


def test_the_period_is_the_one_the_dependency_warning_uses():
    inside = [{"last_checked": (NOW - timedelta(hours=47)).strftime("%Y-%m-%d %H:%M:%S")}]
    outside = [{"last_checked": (NOW - timedelta(hours=49)).strftime("%Y-%m-%d %H:%M:%S")}]
    assert KospexWeb.dependency_freshness(inside, now=NOW)["stale"] is False
    assert KospexWeb.dependency_freshness(outside, now=NOW)["stale"] is True


@pytest.fixture
def db(tmp_path, monkeypatch):
    return build(tmp_path, monkeypatch)


def _html(db, id, last_sync):
    db.execute(f"UPDATE {KospexSchema.TBL_REPOS} SET last_sync = ? WHERE _repo_id = ?",
               [last_sync, A])
    request = Request({"type": "http", "method": "GET", "path": f"/dependencies/{id}",
                       "headers": [], "query_string": b"", "app": kweb2.app})
    return kweb2.dependencies(request, id=id, file_path="package.json").body.decode()


def _warning(html):
    return html.split('id="sync_warning"')[1].split("</div>")[0]


def test_an_old_sync_is_warned_about_with_the_fix(db):
    warning = _warning(_html(db, A, "2026-11-22T17:45:50+11:00"))
    assert "2026-11-22T17:45:50+11:00" in warning
    assert "out of date" in warning
    assert f"kgit pull {A}" in warning


def test_a_repository_never_synced_is_warned_about(db):
    assert "never" in _warning(_html(db, A, None)).lower()


def test_a_recent_sync_is_not_warned_about(db):
    recent = datetime.now(timezone.utc).isoformat()
    assert 'id="sync_warning"' not in _html(db, A, recent)


@pytest.mark.parametrize("repo_id", [
    "github.com~acme~nope",
    "github.com~acme~x;touch${IFS}/tmp/pwned",
    "github.com~acme~$(id)"])
def test_a_repository_not_in_the_database_gets_no_fix_command(db, repo_id):
    """The id comes from the request path and the warning tells the user to paste
    a command, so an unknown id must never be echoed into it (CWE-77)."""
    from kospex_query import KospexQuery
    assert kweb2._sync_warning(KospexQuery(), repo_id) is None


def _repo_html(db, last_sync):
    db.execute(f"UPDATE {KospexSchema.TBL_REPOS} SET last_sync = ? WHERE _repo_id = ?",
               [last_sync, A])
    request = Request({"type": "http", "method": "GET", "path": f"/repo/{A}",
                       "headers": [], "query_string": b"", "app": kweb2.app})
    return kweb2.repo(request, repo_id=A).body.decode()


def test_the_repository_page_warns_about_an_old_sync(db):
    html = _repo_html(db, "2026-11-22T17:45:50+11:00")
    assert f"kgit pull {A}" in _warning(html)
    # under the name and "Repository", before the commit summary
    assert html.index('id="sync_warning"') < html.index("Commit Summary")


def test_the_repository_page_has_no_warning_after_a_recent_sync(db):
    assert 'id="sync_warning"' not in _repo_html(db, datetime.now(timezone.utc).isoformat())


def test_other_scopes_have_no_sync_warning(db):
    request = Request({"type": "http", "method": "GET", "path": "/dependencies/",
                       "headers": [], "query_string": b"", "app": kweb2.app})
    html = kweb2.dependencies(request, id=None, file_path=None).body.decode()
    assert 'id="sync_warning"' not in html
