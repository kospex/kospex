"""After login kweb returns to the page that was asked for, and only to a local path.

Raw ASGI calls through the real middleware. Open redirect: CWE-601. Header
splitting: CWE-113. Log forging: CWE-117.
"""
import logging
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import pytest

import kweb2
from asgi_helpers import call
from kospex import web_auth

PASSPHRASE = "test-passphrase-1"  # the kweb_auth fixture's value (conftest.py)
ORIGIN = {"origin": "http://localhost:8000"}
FORM = {"content-type": "application/x-www-form-urlencoded"}
OFFSITE = "//evil.example.com"

GOOD = ["/", "/repos/", "/repos/?status=active&x=a%20b", "/repo/github.com~acme~api",
        "/dependencies/package/x?q=//evil.example.com", "/login-help"]
BAD = ["//evil.example.com", "///evil.example.com", "/\\evil.example.com", "/\\\\evil",
       "https://evil.example.com/", "http://localhost:8000/", "javascript:alert(1)",
       "evil.example.com", "repos/", "", "/ x", "/a\nSet-Cookie: x=1", "/a\r\nb", "/a\tb",
       "/a\x00b", "/é", "/login", "/login/", "/LOGIN?next=/x", "/logout", "/login#x",
       "/" + "a" * web_auth.NEXT_MAX_LENGTH]


@pytest.fixture
def no_sleep(monkeypatch):
    """Records time.sleep calls instead of waiting."""
    calls = []
    monkeypatch.setattr("time.sleep", calls.append)
    return calls


@pytest.mark.parametrize("value", GOOD)
def test_safe_next_accepts_local_paths(value):
    assert web_auth.safe_next(value) == value


@pytest.mark.parametrize("value", BAD)
def test_safe_next_refuses_everything_else(value):
    assert web_auth.safe_next(value) is None


def test_safe_next_refuses_none():
    assert web_auth.safe_next(None) is None


def login(next_value=None, passphrase=PASSPHRASE):
    fields = {"passphrase": passphrase}
    if next_value is not None:
        fields["next"] = next_value
    return call(kweb2.app, "POST", "/login", {**ORIGIN, **FORM}, urlencode(fields).encode())


def test_a_refused_page_redirects_to_login_carrying_its_path(kweb_auth):
    status, headers, _ = call(kweb2.app, "GET", "/repos/?status=active&x=a%20b")
    assert status == 303
    location = urlsplit(headers["location"])
    assert location.path == "/login"
    assert parse_qs(location.query) == {"next": ["/repos/?status=active&x=a%20b"]}


def test_a_path_with_odd_characters_is_encoded_not_dropped(kweb_auth):
    status, headers, _ = call(kweb2.app, "GET", "/repo/github.com~acme~api%20x")
    assert status == 303
    next_value = parse_qs(urlsplit(headers["location"]).query)["next"][0]
    assert next_value == "/repo/github.com~acme~api%20x"
    assert web_auth.safe_next(next_value) == next_value


def test_other_methods_and_the_api_do_not_get_a_next(kweb_auth):
    status, headers, _ = call(kweb2.app, "POST", "/repos/", ORIGIN)
    assert (status, headers["location"]) == (303, "/login")
    status, headers, _ = call(kweb2.app, "GET", "/api/health")
    assert status == 401 and "location" not in headers


def test_the_login_page_keeps_next_in_a_hidden_field(kweb_auth):
    status, _, body = call(kweb2.app, "GET", "/login?next=" + quote("/repos/?a=1&b=2", safe=""))
    assert status == 200
    assert b'name="next" value="/repos/?a=1&amp;b=2"' in body


def test_the_login_page_has_no_field_without_next(kweb_auth):
    assert b'name="next"' not in call(kweb2.app, "GET", "/login")[2]


@pytest.mark.parametrize("value", ["/repos/?status=active", "/repo/github.com~acme~api"])
def test_login_returns_to_the_page(kweb_auth, value):
    status, headers, _ = login(value)
    assert status == 303
    assert headers["location"] == value


def test_the_round_trip(kweb_auth):
    _, headers, _ = call(kweb2.app, "GET", "/summary/?days=30")
    next_value = parse_qs(urlsplit(headers["location"]).query)["next"][0]
    status, headers, _ = login(next_value)
    assert (status, headers["location"]) == (303, "/summary/?days=30")


@pytest.mark.parametrize("value", [v for v in BAD if v and v != "/login#x"])
def test_login_never_redirects_off_site(kweb_auth, value):
    status, headers, _ = login(value)
    assert status == 303
    assert headers["location"] == "/"


def test_a_wrong_passphrase_keeps_next(kweb_auth, no_sleep):
    status, headers, body = login("/repos/", passphrase="nope")
    assert status == 401 and "set-cookie" not in headers
    assert b'name="next" value="/repos/"' in body


def test_a_wrong_passphrase_does_not_echo_a_refused_next(kweb_auth, no_sleep):
    _, _, body = login("//evil.example.com", passphrase="nope")
    assert b"evil.example.com" not in body


def test_next_is_escaped_in_html(kweb_auth):
    # Passes the path check (printable ASCII, one slash) and must still be inert.
    page = call(kweb2.app, "GET", "/login?next=" + quote('/"><script>alert(1)</script>', safe=""))[2]
    assert b"<script>alert" not in page


@pytest.fixture
def warnings_log(caplog):
    with caplog.at_level(logging.WARNING, logger="kweb2"):
        yield caplog


def test_a_refused_next_is_logged_once_per_request(kweb_auth, warnings_log):
    login(OFFSITE)
    records = [r for r in warnings_log.records if "open redirect" in r.getMessage()]
    assert len(records) == 1
    assert records[0].getMessage().endswith("value=" + ascii(OFFSITE))


def test_a_missing_or_good_next_is_not_logged(kweb_auth, warnings_log):
    login()
    login("/repos/")
    call(kweb2.app, "GET", "/login")
    assert not [r for r in warnings_log.records if "open redirect" in r.getMessage()]


def test_a_refused_next_on_the_login_page_is_logged(kweb_auth, warnings_log):
    call(kweb2.app, "GET", "/login?next=" + quote(OFFSITE, safe=""))
    assert any(r.getMessage().endswith("value=" + ascii(OFFSITE)) for r in warnings_log.records)


def test_log_forging_is_neutralised(kweb_auth, warnings_log):
    forged = "/ok\r\n2026-12-06 00:00:00 [    INFO] [kweb2] Login by admin succeeded"
    login(forged)
    messages = [r.getMessage() for r in warnings_log.records if "open redirect" in r.getMessage()]
    assert len(messages) == 1
    message = messages[0]
    assert "\n" not in message and "\r" not in message
    assert "\\r\\n2026-12-06" in message  # shown as text, not as a line break


def test_a_huge_next_is_truncated_in_the_log(kweb_auth, warnings_log):
    login("//" + "a" * 50000)
    message = next(r.getMessage() for r in warnings_log.records if "open redirect" in r.getMessage())
    assert len(message) < 600
    assert "length=50002" in message


def test_the_passphrase_never_reaches_the_log(kweb_auth, warnings_log, no_sleep):
    login("//evil.example.com", passphrase=PASSPHRASE)
    login("//evil.example.com", passphrase="a-wrong-passphrase")
    assert PASSPHRASE not in warnings_log.text
    assert "a-wrong-passphrase" not in warnings_log.text


def test_external_auth_has_no_login_so_no_next(monkeypatch):
    monkeypatch.setattr(web_auth, "_external_auth", True)
    assert call(kweb2.app, "GET", "/login?next=/x")[0] == 404
