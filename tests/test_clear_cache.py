"""/clear-cache changes server state, so it is not a GET (CWE-650).

The Origin check covers every method but GET, HEAD and OPTIONS, so a GET that
empties the cache could be triggered by any page counted as the same site.
"""
import pytest

import kweb2
from asgi_helpers import call

ORIGIN = "http://localhost:8000"


@pytest.fixture
def cached(monkeypatch):
    cleared = []
    monkeypatch.setattr(kweb2.request_cache, "clear", lambda: cleared.append(True))
    return cleared


def test_get_does_not_clear_the_cache(kweb_cookie, cached):
    status, _, _ = call(kweb2.app, "GET", "/clear-cache", headers=kweb_cookie)

    # kweb's catch-all GET route answers, so 404 rather than 405.
    assert status == 404
    assert cached == []


def test_post_with_a_matching_origin_clears_the_cache(kweb_cookie, cached):
    status, _, _ = call(
        kweb2.app, "POST", "/clear-cache", headers={**kweb_cookie, "origin": ORIGIN})

    assert status == 200
    assert cached == [True]


def test_post_from_another_port_is_refused(kweb_cookie, cached):
    status, _, _ = call(
        kweb2.app, "POST", "/clear-cache",
        headers={**kweb_cookie, "origin": "http://localhost:9999"})

    assert status == 403
    assert cached == []
