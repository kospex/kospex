"""/repos/ reads developer_stats rather than aggregating the commits table.

Commits, authors, last commit, developer statuses and active developers come
from developer_stats. Committers are not stored there, so they are still
counted from commits. A repo whose stats are missing or out of date is read
from commits instead.

Results are compared with repos() on the same DB.
"""
from datetime import datetime, timedelta, timezone

import pytest
from starlette.requests import Request

import kospex_schema as KospexSchema
from kospex_query import KospexQuery

REPOS = {
    "github.com~acme~api": ("github.com", "acme", "api"),
    "github.com~acme~web": ("github.com", "acme", "web"),
    "gitlab.com~beta~~sub~svc": ("gitlab.com", "beta/sub", "svc"),
}


# The one "now" for commit dates. Code that counts days from today is given the
# same instant, so a run that crosses midnight UTC does not add a day.
NOW = datetime.now(timezone.utc)


def _when(days_ago, offset_hours=0):
    moment = NOW - timedelta(days=days_ago)
    return moment.astimezone(timezone(timedelta(hours=offset_hours))).isoformat(timespec="seconds")


# (repo_id, author, committer, committer_when)
COMMITS = [
    ("github.com~acme~api", "dev@example.com", "dev@example.com", _when(10)),
    ("github.com~acme~api", "dev@example.com", "merge@example.com", _when(500)),
    ("github.com~acme~api", "old@example.com", "old@example.com", _when(400)),
    # An hour inside the 90 days, written with a -10:00 offset: compared as
    # text it sorts before the UTC cutoff and is missed.
    ("github.com~acme~api", "tz@example.com", "tz@example.com", _when(90 - 1 / 24, -10)),
    ("github.com~acme~web", "Dev@Example.com", "merge@example.com", _when(120)),
    ("github.com~acme~web", "dev@example.com", "merge@example.com", _when(200)),
    ("gitlab.com~beta~~sub~svc", "new@example.com", "new@example.com", _when(1)),
]

SCOPES = [
    {},
    {"org_key": "github.com~acme"},
    {"org_key": "gitlab.com~beta~~sub"},
    {"server": "github.com"},
]


@pytest.fixture
def db(tmp_path, monkeypatch):
    from kospex.habitat_config import HabitatConfig

    home = tmp_path / "kospex_home"
    home.mkdir()
    monkeypatch.setenv("KOSPEX_HOME", str(home))
    monkeypatch.setenv("KOSPEX_DB", str(home / "kospex.db"))
    HabitatConfig.reset_instance()
    db = KospexSchema.connect_or_create_kospex_db()
    for repo_id, (server, owner, repo) in REPOS.items():
        db["repos"].insert({"_repo_id": repo_id, "_git_server": server,
                            "_git_owner": owner, "_git_repo": repo})
    for i, (repo_id, author, committer, when) in enumerate(COMMITS):
        server, owner, repo = REPOS[repo_id]
        db["commits"].insert({
            "hash": f"h{i}", "_repo_id": repo_id, "_git_server": server,
            "_git_owner": owner, "_git_repo": repo,
            "author_email": author, "committer_email": committer,
            "author_when": when, "committer_when": when,
            "parents": 1, "_files": 1,
        })
    kq = KospexQuery(kospex_db=db)
    for repo_id in REPOS:
        kq.update_developer_stats(repo_id)
    return db


@pytest.mark.parametrize("scope", SCOPES, ids=lambda s: str(s) or "estate")
def test_repo_summaries_match_repos(db, scope):
    kq = KospexQuery(kospex_db=db)
    expected = kq.repos(**scope)
    assert expected, "an empty scope would prove nothing"
    rows = kq.repo_summaries(**scope)
    # days_ago is rounded from "now", so two calls can differ by one step
    ages = [row.pop("days_ago") for row in rows]
    assert ages == pytest.approx([row.pop("days_ago") for row in expected], abs=0.02)
    assert rows == expected


def test_active_devs_from_stats_compares_times_not_text(db):
    kq = KospexQuery(kospex_db=db)
    assert kq.active_devs_from_stats() == {
        "github.com~acme~api": 2,       # dev and tz, not old
        "gitlab.com~beta~~sub~svc": 1,
    }


def test_active_devs_from_stats_ignores_the_snapshot_column(db):
    # commits_last_90_days is fixed at the time the row was built
    db.execute("UPDATE developer_stats SET commits_last_90_days = 99")
    db.conn.commit()
    kq = KospexQuery(kospex_db=db)
    assert "github.com~acme~web" not in kq.active_devs_from_stats()


def _blank_author_commit(db):
    server, owner, repo = REPOS["github.com~acme~api"]
    db["commits"].insert({
        "hash": "blank", "_repo_id": "github.com~acme~api", "_git_server": server,
        "_git_owner": owner, "_git_repo": repo, "author_email": "",
        "committer_email": "dev@example.com", "author_when": _when(5),
        "committer_when": _when(5), "parents": 1, "_files": 1})
    KospexQuery(kospex_db=db).update_developer_stats("github.com~acme~api")


def test_a_blank_author_email_is_still_an_author(db):
    _blank_author_commit(db)
    kq = KospexQuery(kospex_db=db)
    expected = {r["_repo_id"]: r["authors"] for r in kq.repos()}
    assert expected["github.com~acme~api"] == 4  # dev, old, tz and the blank one
    assert {r["_repo_id"]: r["authors"] for r in kq.repo_summaries()} == expected
    assert kq.active_devs_from_stats()["github.com~acme~api"] == 3  # not old


@pytest.mark.parametrize("gap", [
    "DELETE FROM developer_stats WHERE _repo_id = 'github.com~acme~api'",
    "UPDATE developer_stats SET last_authored = NULL WHERE _repo_id = 'github.com~acme~api'",
], ids=["repo without stats", "repo not rebuilt"])
def test_a_gap_repo_keeps_its_active_and_developer_figures(db, gap):
    _blank_author_commit(db)
    kq = KospexQuery(kospex_db=db)
    active, counts = kq.active_devs_from_stats(), kq.developer_status_counts({})
    assert active["github.com~acme~api"], "an inactive repo would prove nothing"
    db.execute(gap)
    db.conn.commit()
    assert kq.active_devs_from_stats() == active
    assert kq.developer_status_counts({}) == counts


# --- the /repos/ route -------------------------------------------------------

@pytest.fixture
def kweb(db):
    import kweb2
    kweb2.request_cache.clear()
    yield kweb2
    kweb2.request_cache.clear()


def _page(kweb, query=b""):
    request = Request({"type": "http", "method": "GET", "path": "/repos/",
                       "query_string": query, "headers": []})
    response = kweb.repos(request)
    assert response.status_code == 200
    return response.context


def _forbid(monkeypatch, *names):
    for name in names:
        def boom(*a, _name=name, **k):
            raise AssertionError(f"/repos/ called {_name}()")
        monkeypatch.setattr(KospexQuery, name, boom)


@pytest.mark.parametrize("query, scope", [
    (b"", {}),
    (b"org_key=github.com~acme", {"org_key": "github.com~acme"}),
    (b"server=github.com", {"server": "github.com"}),
], ids=["estate", "org", "server"])
def test_the_page_reads_developer_stats(kweb, monkeypatch, query, scope):
    kq = KospexQuery()
    expected = {r["_repo_id"]: r for r in kq.repos(**scope)}
    statuses = kq.developer_status_counts(scope)
    active = kq.active_devs_from_stats()
    _forbid(monkeypatch, "repos", "developers", "active_devs")

    context = _page(kweb, query)

    assert {r["_repo_id"] for r in context["data"]} == set(expected)
    for row in context["data"]:
        for column in ("commits", "authors", "committers", "last_commit", "status"):
            assert row[column] == expected[row["_repo_id"]][column], column
        assert row["active_devs"] == active.get(row["_repo_id"], 0)
    assert [d["count"] for d in context["dev_counts"]] == [
        statuses[band] for band in ("active", "aging", "stale", "unmaintained")]


@pytest.mark.parametrize("gap", [
    "DELETE FROM developer_stats WHERE _repo_id = 'github.com~acme~web'",
    "UPDATE developer_stats SET last_authored = NULL WHERE _repo_id = 'github.com~acme~web'",
], ids=["repo without stats", "repo not rebuilt"])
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
    assert rows["github.com~acme~api"]["commits"] == 1000 + 3  # old, then dev 2 + tz 1
    assert {k: v["active_devs"] for k, v in rows.items()} == {
        k: active.get(k, 0) for k in expected}
