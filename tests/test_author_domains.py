"""Author email domains: the list, and the authors behind one domain.

email_domains() reads developer_stats all time (fast) and commits for a window.
Both must agree with domain_authors(), or a linked row would list other people.
"""
import os

import pytest
import sqlite_utils

import kospex_schema as KospexSchema
from kospex_query import KospexQuery

RECENT = "2099-01-01T00:00:00+00:00"
OLD = "2001-01-01T00:00:00+00:00"


@pytest.fixture(autouse=True)
def _preserve_kospex_env():
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture
def kq():
    db = sqlite_utils.Database(memory=True)
    db.execute(KospexSchema.SQL_CREATE_COMMITS)
    db.execute(KospexSchema.SQL_CREATE_DEVELOPER_STATS)
    rows = [  # repo, hash, email, when
        ("r1", "a", "ann@acme.com", RECENT),
        ("r1", "b", "ann@acme.com", OLD),
        ("r2", "c", "ann@acme.com", RECENT),
        ("r1", "d", "bob@acme.com", OLD),
        ("r1", "e", "cy@notacme.com", RECENT),
    ]
    for repo, h, email, when in rows:
        db[KospexSchema.TBL_COMMITS].insert(
            {"_repo_id": repo, "hash": h, "author_email": email,
             "author_when": when, "committer_when": when},
            pk=["_repo_id", "hash"])
    stats = [("r1", "ann@acme.com", 2, RECENT), ("r2", "ann@acme.com", 1, RECENT),
             ("r1", "bob@acme.com", 1, OLD), ("r1", "cy@notacme.com", 1, RECENT)]
    for repo, email, n, last in stats:
        db[KospexSchema.TBL_DEVELOPER_STATS].insert(
            {"_repo_id": repo, "author_email": email, "total_commits": n,
             "last_commit": last})
    return KospexQuery(kospex_db=db)


def _by_domain(rows):
    return {r["domain"]: r["addresses"] for r in rows}


def test_all_time_counts_distinct_addresses(kq):
    assert _by_domain(kq.email_domains()) == {"acme.com": 2, "notacme.com": 1}


def test_window_counts_only_recent_authors(kq):
    assert _by_domain(kq.email_domains(days=365)) == {"acme.com": 1, "notacme.com": 1}


def test_domain_authors_all_time(kq):
    rows = kq.domain_authors("acme.com")
    assert [(r["author_email"], r["commits"], r["repos"]) for r in rows] == [
        ("ann@acme.com", 3, 2), ("bob@acme.com", 1, 1)]


def test_domain_authors_window(kq):
    rows = kq.domain_authors("acme.com", days=365)
    assert [(r["author_email"], r["commits"], r["repos"]) for r in rows] == [
        ("ann@acme.com", 2, 2)]


def test_domain_match_is_exact_not_a_suffix(kq):
    emails = {r["author_email"] for r in kq.domain_authors("acme.com")}
    assert "cy@notacme.com" not in emails
    assert kq.domain_authors("nope.example") == []


def test_list_and_detail_agree(kq):
    for days in (None, 365):
        for domain, n in _by_domain(kq.email_domains(days=days)).items():
            assert len(kq.domain_authors(domain, days=days)) == n


def _page(monkeypatch, kq, handler, path, query_string="", **kwargs):
    from starlette.requests import Request

    import kweb2
    monkeypatch.setattr(kweb2, "KospexQuery", lambda: kq)
    request = Request({
        "type": "http", "method": "GET", "path": path, "headers": [],
        "query_string": query_string.encode(), "app": kweb2.app,
        "router": kweb2.app.router, "server": ("localhost", 8000),
        "scheme": "http", "root_path": "",
    })
    response = getattr(kweb2, handler)(request, **kwargs)
    return response.body.decode()


def test_list_page_links_each_domain(monkeypatch, kq):
    body = _page(monkeypatch, kq, "author_domains", "/meta/author-domains")
    assert 'href="/meta/author-domains/acme.com"' in body


def test_list_page_link_keeps_the_window(monkeypatch, kq):
    body = _page(monkeypatch, kq, "author_domains", "/meta/author-domains", "days=365")
    assert 'href="/meta/author-domains/acme.com?days=365"' in body


def test_domain_page_lists_authors_linked_to_developer_view(monkeypatch, kq):
    body = _page(monkeypatch, kq, "author_domain_authors",
                 "/meta/author-domains/acme.com", domain="acme.com")
    assert 'href="/developers/?author_email=ann%40acme.com"' in body
    assert "bob@acme.com" in body
    assert "cy@notacme.com" not in body


def test_domain_page_rejects_a_bad_window(monkeypatch, kq):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        _page(monkeypatch, kq, "author_domain_authors",
              "/meta/author-domains/acme.com", "days=abc", domain="acme.com")
    assert exc.value.status_code == 400
