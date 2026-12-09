"""kweb requires a login: a session cookie for pages, or a bearer token for /api/.

Driven as raw ASGI calls (tests/asgi_helpers.py), so every request goes through
the real middleware stack. Design: changes/202612-kweb-single-user-auth.md
"""
import asyncio
import json
import logging
import re
import threading
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader
from starlette.applications import Starlette
from starlette.routing import Mount

import kweb2
from asgi_helpers import call
TEST_PASSPHRASE = "test-passphrase-1"  # the kweb_auth fixture's values (conftest.py)
TEST_API_TOKEN = "t" * 32
from kospex import web_auth
from kospex.habitat_config import HabitatConfig

PUBLIC = {"/login", "/health"}
ORIGIN = {"origin": "http://localhost:8000"}
FORM = {"content-type": "application/x-www-form-urlencoded"}
BEARER = {"authorization": f"Bearer {TEST_API_TOKEN}"}


@pytest.fixture
def no_sleep(monkeypatch):
    """Records time.sleep calls instead of waiting."""
    calls = []
    monkeypatch.setattr("time.sleep", calls.append)
    return calls


@pytest.fixture
def external(monkeypatch):
    """kweb with access control handed to a host application; restored after."""
    monkeypatch.setattr(web_auth, "_external_auth", False)

    def no_state():
        raise AssertionError("auth state must not be read under external auth")

    monkeypatch.setattr(web_auth, "get_state", no_state)
    kweb2.use_external_auth()
    assert web_auth.external_auth()


def login(passphrase, host="localhost:8000", origin=None):
    origin = origin if origin is not None else f"http://{host}"
    headers = {**FORM, "host": host}
    if origin:
        headers["origin"] = origin
    body = urlencode({"passphrase": passphrase}).encode()
    return call(kweb2.app, "POST", "/login", headers, body)


def session_cookie(headers):
    cookie = SimpleCookie()
    cookie.load(headers["set-cookie"])
    (morsel,) = cookie.values()
    return morsel


# --- enforcement -------------------------------------------------------------

def _all_routes(routes, prefix=""):
    """(path, route) for every route, including those of included routers."""
    for route in routes:
        if isinstance(route, Mount):
            yield prefix + route.path, route
        elif hasattr(route, "original_router"):  # FastAPI's include_router()
            yield from _all_routes(route.original_router.routes,
                                   prefix + route.include_context.prefix)
        else:
            assert route.path and route.methods, route  # an unknown kind fails here
            yield prefix + route.path, route


def _assert_needs_login(method, path, headers=None):
    """No credentials: 401 JSON on /api/, otherwise 303 to /login."""
    status, response_headers, body = call(kweb2.app, method, path, headers)
    if path.startswith("/api/"):
        assert status == 401, (method, path)
        assert response_headers["content-type"] == "application/json"
        assert response_headers["www-authenticate"] == "Bearer"
        assert json.loads(body) == {"error": "unauthorized"}
    else:
        assert status == 303, (method, path)
        assert urlsplit(response_headers["location"]).path == "/login"  # a GET also carries ?next=


def test_every_route_refuses_without_credentials(kweb_auth):
    checked = set()
    for route_path, route in _all_routes(kweb2.app.routes):
        if isinstance(route, Mount):
            assert route_path == "/static"
            continue
        if route_path in PUBLIC:
            continue
        path = re.sub(r"\{[^}]+\}", "x", route_path)
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            if method == "GET":
                _assert_needs_login(method, path)
            else:
                assert call(kweb2.app, method, path)[0] == 403, (method, path)
                # A matching Origin passes the write check, never the login.
                _assert_needs_login(method, path, ORIGIN)
            checked.add(route_path)
    assert {"/docs", "/openapi.json", "/logout", "/api/health"} <= checked
    assert len(checked) >= 60


@pytest.mark.parametrize("path", ["/help/", "/repos/", "/api/health", "/api/repos/"])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_matching_origin_alone_does_not_log_in(kweb_auth, method, path):
    _assert_needs_login(method, path, ORIGIN)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "PROPFIND"])
def test_any_unsafe_method_needs_an_origin(kweb_auth, method):
    status, headers, body = call(kweb2.app, method, "/help/")
    assert status == 403
    assert headers["content-type"] == "application/json"


def test_public_paths_need_nothing(kweb_auth):
    assert call(kweb2.app, "GET", "/login")[0] == 200
    assert call(kweb2.app, "GET", "/health")[0] == 200
    assert call(kweb2.app, "GET", "/static/favicon.ico")[0] == 200


def test_public_paths_are_exact(kweb_auth):
    for path in ("/login/", "/health/", "/loginx", "/static", "/api/health"):
        assert call(kweb2.app, "GET", path)[0] in (303, 401), path


def test_session_cookie_opens_pages_and_api(kweb_cookie):
    assert call(kweb2.app, "GET", "/help/", kweb_cookie)[0] == 200
    assert call(kweb2.app, "GET", "/api/health", kweb_cookie)[0] == 200


@pytest.mark.parametrize("host, scheme, name", [
    ("localhost:8037", "http", "kospex_session_8037"),
    ("localhost", "http", "kospex_session_80"),
    ("localhost", "https", "kospex_session_443"),
    ("[::1]:8000", "http", "kospex_session_8000"),
    ("[::1]", "http", "kospex_session_80"),
    ("localhost:x", "http", "kospex_session_80"),
    ("localhost:", "http", "kospex_session_80"),
    ("localhost:٨٠", "http", "kospex_session_80"),
])
def test_cookie_name_follows_the_host_port(host, scheme, name):
    scope = {"type": "http", "scheme": scheme,
             "headers": [(b"host", host.encode("utf-8"))]}
    assert web_auth.cookie_name(scope) == name


def test_cookie_name_without_a_host_header():
    assert web_auth.cookie_name({"type": "http", "scheme": "http", "headers": []}) \
        == "kospex_session_80"


@pytest.mark.parametrize("host, name", [
    ("localhost:8037", "kospex_session_8037"),
    ("localhost", "kospex_session_80"),
])
def test_login_names_the_cookie_after_the_host_port(kweb_auth, host, name):
    status, headers, _ = login(TEST_PASSPHRASE, host=host)
    assert status == 303
    assert session_cookie(headers).key == name


def test_two_ports_keep_separate_sessions(kweb_auth):
    first = session_cookie(login(TEST_PASSPHRASE, host="localhost:8000")[1])
    second = session_cookie(login(TEST_PASSPHRASE, host="localhost:8037")[1])
    both = {"cookie": f"{first.key}={first.value}; {second.key}={second.value}"}
    assert call(kweb2.app, "GET", "/help/", {**both, "host": "localhost:8000"})[0] == 200
    assert call(kweb2.app, "GET", "/help/", {**both, "host": "localhost:8037"})[0] == 200
    # Each cookie only opens its own port.
    only_first = {"cookie": f"{first.key}={first.value}", "host": "localhost:8037"}
    assert call(kweb2.app, "GET", "/help/", only_first)[0] == 303


@pytest.mark.parametrize("value", ["nope", "", "é", "a;b=c"])
def test_made_up_cookie_is_refused(kweb_auth, value):
    headers = {"cookie": f"kospex_session_8000={value}".encode("utf-8")}
    status, response_headers, _ = call(kweb2.app, "GET", "/help/", headers)
    assert status == 303
    assert urlsplit(response_headers["location"]).path == "/login"


def test_session_expires_after_8_hours():
    assert web_auth.SESSION_SECONDS == 8 * 3600
    now = [1000.0]
    store = web_auth.SessionStore(clock=lambda: now[0])
    token = store.create()
    now[0] = 1000.0 + web_auth.SESSION_SECONDS - 1
    assert store.valid(token)
    now[0] = 1000.0 + web_auth.SESSION_SECONDS
    assert not store.valid(token)


def test_expired_sessions_are_dropped_when_one_is_created():
    now = [0.0]
    store = web_auth.SessionStore(ttl=10, clock=lambda: now[0])
    old = store.create()
    now[0] = 10.0
    new = store.create()
    assert old not in store._sessions
    assert new in store._sessions


def test_session_tokens_are_long_and_distinct():
    store = web_auth.SessionStore()
    tokens = {store.create() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(token) >= 43 for token in tokens)
    assert not store.valid(None)
    assert not store.valid("")


def test_bearer_opens_api_only(kweb_auth):
    assert call(kweb2.app, "GET", "/api/health", BEARER)[0] == 200
    lower = {"authorization": f"bearer {TEST_API_TOKEN}"}
    assert call(kweb2.app, "GET", "/api/health", lower)[0] == 200
    status, headers, _ = call(kweb2.app, "GET", "/help/", BEARER)
    assert status == 303
    assert urlsplit(headers["location"]).path == "/login"


@pytest.mark.parametrize("value", [
    "Bearer " + "u" * 32,
    "Basic x",
    "Bearer",
    "Bearer ",
    TEST_API_TOKEN,
    "Bearer " + TEST_API_TOKEN + "x",
    "Bearer " + TEST_API_TOKEN[:-1],
    "Bearer \xc3\xa9" + TEST_API_TOKEN,
])
def test_bad_bearer_is_401(kweb_auth, value):
    status, headers, body = call(kweb2.app, "GET", "/api/health", {"authorization": value})
    assert status == 401
    assert headers["content-type"] == "application/json"
    assert headers["www-authenticate"] == "Bearer"
    assert json.loads(body) == {"error": "unauthorized"}


def test_bearer_off_when_no_token_configured():
    state = web_auth.AuthState(
        settings=web_auth.AuthSettings(passphrase=TEST_PASSPHRASE, api_token=None))
    previous = web_auth._state
    web_auth.set_state(state)
    try:
        assert not state.check_bearer(f"Bearer {TEST_API_TOKEN}")
        assert not state.check_bearer("Bearer ")
        assert call(kweb2.app, "GET", "/api/health", BEARER)[0] == 401
    finally:
        web_auth.set_state(previous)


# --- login and logout --------------------------------------------------------

def test_login_sets_the_cookie_and_redirects_home(kweb_auth):
    status, headers, _ = login(TEST_PASSPHRASE)
    assert status == 303
    assert headers["location"] == "/"
    morsel = session_cookie(headers)
    assert morsel.key == "kospex_session_8000"
    assert morsel["httponly"]
    assert morsel["samesite"].lower() == "strict"
    assert morsel["path"] == "/"
    assert not morsel["secure"]
    assert kweb_auth.sessions.valid(morsel.value)
    cookie = {"cookie": f"{morsel.key}={morsel.value}"}
    assert call(kweb2.app, "GET", "/help/", cookie)[0] == 200


def test_login_wrong_passphrase_is_401_and_delayed(kweb_auth, no_sleep):
    status, headers, body = login("not-the-passphrase")
    assert status == 401
    assert no_sleep == [1]
    assert "set-cookie" not in headers
    assert b"Incorrect passphrase" in body
    assert b'name="passphrase"' in body


def test_login_page_has_one_password_field(kweb_auth):
    status, _, body = call(kweb2.app, "GET", "/login")
    assert status == 200
    page = body.decode()
    assert page.count("<input") == 1
    assert 'type="password"' in page
    assert 'name="passphrase"' in page
    assert "autofocus" in page
    assert "Incorrect passphrase" not in page
    assert 'action="/logout"' not in page


def test_login_page_says_it_is_single_user_localhost_only(kweb_auth):
    page = call(kweb2.app, "GET", "/login")[2].decode()
    assert "Single User, Localhost Only Mode" in page
    # Between the heading and the passphrase field
    assert page.index("Log in</h1>") < page.index('id="login_mode"') < page.index('name="passphrase"')


def test_login_accepts_surrounding_whitespace(kweb_auth):
    assert login(f"  {TEST_PASSPHRASE} \n")[0] == 303


def test_login_non_ascii_passphrase(no_sleep):
    previous = web_auth._state
    web_auth.set_state(web_auth.AuthState(
        settings=web_auth.AuthSettings(passphrase="pässword-1", api_token=None)))
    try:
        assert login("pässword-1")[0] == 303
        assert login("password-1")[0] == 401
        assert login("pässword-2")[0] == 401
    finally:
        web_auth.set_state(previous)


def test_login_without_a_passphrase_field_is_401(kweb_auth, no_sleep):
    headers = {**FORM, **ORIGIN}
    status, response_headers, _ = call(kweb2.app, "POST", "/login", headers, b"")
    assert status == 401
    assert "set-cookie" not in response_headers
    status, _, _ = call(kweb2.app, "POST", "/login", headers, b"other=x")
    assert status == 401


def test_one_login_check_at_a_time(kweb_auth, monkeypatch):
    """A guess made while another is being checked or delayed gets 429, and its
    passphrase is not checked: parallel requests cannot multiply the guess rate
    (CWE-307)."""
    in_delay, finish_delay = threading.Event(), threading.Event()

    def held_sleep(seconds):
        in_delay.set()
        assert finish_delay.wait(10)

    monkeypatch.setattr("time.sleep", held_sleep)
    checks = []
    real_check = web_auth.AuthState.check_passphrase

    def counting_check(self, value):
        checks.append(value)
        return real_check(self, value)

    monkeypatch.setattr(web_auth.AuthState, "check_passphrase", counting_check)
    first = []
    worker = threading.Thread(target=lambda: first.append(login("wrong-guess-1")))
    worker.start()
    try:
        assert in_delay.wait(10)
        status, headers, body = login(TEST_PASSPHRASE)
        assert status == 429
        assert "set-cookie" not in headers
        assert b"Try again" in body
        assert b'name="passphrase"' in body
        assert checks == ["wrong-guess-1"]
    finally:
        finish_delay.set()
        worker.join(10)
    assert first[0][0] == 401
    # Released: the next attempt is checked.
    assert login(TEST_PASSPHRASE)[0] == 303
    assert checks == ["wrong-guess-1", TEST_PASSPHRASE]


def test_login_lock_is_released_when_the_check_raises(kweb_auth, monkeypatch):
    def broken(self, value):
        raise RuntimeError("check failed")

    monkeypatch.setattr(web_auth.AuthState, "check_passphrase", broken)
    with pytest.raises(RuntimeError):
        login(TEST_PASSPHRASE)
    monkeypatch.undo()
    assert login(TEST_PASSPHRASE)[0] == 303


def test_login_lock_is_released_after_success_and_failure(kweb_auth, no_sleep):
    assert login(TEST_PASSPHRASE)[0] == 303
    assert login("wrong")[0] == 401
    assert login(TEST_PASSPHRASE)[0] == 303
    assert not kweb2.LOGIN_LOCK.locked()


def test_login_takes_only_a_form(kweb_auth, no_sleep):
    body = json.dumps({"passphrase": TEST_PASSPHRASE}).encode()
    headers = {"content-type": "application/json", **ORIGIN}
    status, response_headers, _ = call(kweb2.app, "POST", "/login", headers, body)
    assert status in (401, 422)
    assert "set-cookie" not in response_headers


def test_logout_removes_the_session(kweb_auth):
    morsel = session_cookie(login(TEST_PASSPHRASE)[1])
    cookie = {"cookie": f"{morsel.key}={morsel.value}"}
    status, headers, _ = call(kweb2.app, "POST", "/logout", {**cookie, **ORIGIN})
    assert status == 303
    assert headers["location"] == "/login"
    cleared = session_cookie(headers)
    assert cleared.key == "kospex_session_8000"
    assert cleared["max-age"] == "0"
    assert not kweb_auth.sessions.valid(morsel.value)
    assert call(kweb2.app, "GET", "/help/", cookie)[0] == 303


def test_logout_needs_an_origin(kweb_cookie, kweb_auth):
    token = kweb_cookie["cookie"].split("=", 1)[1]
    assert call(kweb2.app, "POST", "/logout", kweb_cookie)[0] == 403
    assert kweb_auth.sessions.valid(token)


@pytest.mark.parametrize("origin", [
    "", "null", "http://localhost:9999", "https://localhost:8000",
    "http://evil.example.com", "http://localhost:8000/", "http://localhost",
])
def test_origin_must_match(kweb_auth, no_sleep, origin):
    headers = {**FORM}
    if origin:
        headers["origin"] = origin
    body = urlencode({"passphrase": TEST_PASSPHRASE}).encode()
    status, response_headers, content = call(kweb2.app, "POST", "/login", headers, body)
    assert status == 403
    assert response_headers["content-type"] == "application/json"
    assert "set-cookie" not in response_headers
    assert no_sleep == []


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000"])
def test_origin_matches_either_loopback_name(kweb_auth, host):
    status, headers, _ = login(TEST_PASSPHRASE, host=host, origin=f"http://{host.lower()}")
    assert status == 303


def test_cookie_post_needs_an_origin_on_the_api_too(kweb_cookie):
    assert call(kweb2.app, "POST", "/api/health", kweb_cookie)[0] == 403
    assert call(kweb2.app, "POST", "/api/health", {**kweb_cookie, **ORIGIN})[0] == 405


def test_bearer_post_needs_no_origin(kweb_auth):
    assert call(kweb2.app, "POST", "/api/health", BEARER)[0] == 405


def test_bearer_does_not_excuse_origin_outside_the_api(kweb_cookie):
    assert call(kweb2.app, "POST", "/logout", {**kweb_cookie, **BEARER})[0] == 403


def test_bad_host_is_rejected_before_auth(kweb_auth):
    assert call(kweb2.app, "GET", "/help/", {"host": "evil.example.com"})[0] == 400
    assert call(kweb2.app, "GET", "/login", {"host": "evil.example.com"})[0] == 400


def test_nothing_secret_is_logged(kweb_auth, no_sleep, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    login(TEST_PASSPHRASE)
    login(TEST_PASSPHRASE + "x")
    call(kweb2.app, "GET", "/api/health", BEARER)
    call(kweb2.app, "GET", "/api/health", {"authorization": f"Bearer {TEST_API_TOKEN}x"})
    captured = capsys.readouterr()
    for text in (caplog.text, captured.out, captured.err):
        assert TEST_PASSPHRASE not in text
        assert TEST_API_TOKEN not in text
    assert TEST_PASSPHRASE not in repr(kweb_auth)
    assert TEST_API_TOKEN not in repr(kweb_auth)


def test_pages_show_a_logout_button(kweb_cookie):
    status, _, body = call(kweb2.app, "GET", "/help/", kweb_cookie)
    assert status == 200
    page = body.decode()
    assert '<form method="post" action="/logout"' in page
    assert "window.fetch" in page


# --- state -------------------------------------------------------------------

def test_get_state_builds_from_the_auth_file(monkeypatch, tmp_path):
    monkeypatch.setenv("KOSPEX_HOME", str(tmp_path))
    HabitatConfig.reset_instance()
    seen = []

    def fake_resolve(path, environ):
        seen.append((path, environ))
        return web_auth.AuthSettings(passphrase="from-the-file", api_token=None)

    monkeypatch.setattr(web_auth, "resolve_settings", fake_resolve)
    previous = web_auth._state
    web_auth.set_state(None)
    try:
        state = web_auth.get_state()
        assert web_auth.get_state() is state
        assert seen == [(tmp_path / "kospex.auth.env", web_auth.os.environ)]
        assert state.check_passphrase(" from-the-file ")
        assert not state.check_passphrase("")
    finally:
        web_auth.set_state(previous)


def test_lifespan_stops_on_bad_auth_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("KOSPEX_HOME", str(tmp_path))
    HabitatConfig.reset_instance()

    def broken(path, environ):
        raise web_auth.AuthConfigError("unusable")

    monkeypatch.setattr(web_auth, "resolve_settings", broken)
    previous = web_auth._state
    web_auth.set_state(None)

    async def run():
        async with kweb2.lifespan(kweb2.app):
            pass

    try:
        with pytest.raises(web_auth.AuthConfigError):
            asyncio.run(run())
    finally:
        web_auth.set_state(previous)


def test_websocket_is_closed_not_passed():
    reached = []

    async def inner(scope, receive, send):
        reached.append(scope)

    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    middleware = web_auth.AuthMiddleware(inner)
    asyncio.run(middleware({"type": "websocket", "path": "/ws", "headers": []}, receive, send))
    assert reached == []
    assert sent and sent[-1]["type"] == "websocket.close"


def test_lifespan_scope_passes_through():
    reached = []

    async def inner(scope, receive, send):
        reached.append(scope["type"])

    asyncio.run(web_auth.AuthMiddleware(inner)({"type": "lifespan"}, None, None))
    assert reached == ["lifespan"]


# --- embedding applications --------------------------------------------------

def test_external_auth_opens_routes(external):
    assert call(kweb2.app, "GET", "/help/")[0] == 200
    assert call(kweb2.app, "GET", "/api/health")[0] == 200


def test_external_auth_skips_origin_check(external):
    assert call(kweb2.app, "POST", "/api/health")[0] == 405


def test_external_auth_has_no_login_or_logout(external):
    assert call(kweb2.app, "GET", "/login")[0] == 404
    assert call(kweb2.app, "POST", "/login", {**FORM, **ORIGIN}, b"passphrase=x")[0] == 404
    assert call(kweb2.app, "POST", "/logout", ORIGIN)[0] == 404


def test_external_auth_reads_and_generates_nothing(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("KOSPEX_HOME", str(tmp_path))
    HabitatConfig.reset_instance()
    monkeypatch.setattr(web_auth, "_external_auth", False)

    def refuse(*args, **kwargs):
        raise AssertionError("auth settings must not be read")

    monkeypatch.setattr(web_auth, "resolve_settings", refuse)
    monkeypatch.setattr(web_auth, "load_auth_settings", refuse)
    previous = web_auth._state
    web_auth.set_state(None)
    kweb2.use_external_auth()

    async def run():
        async with kweb2.lifespan(kweb2.app):
            pass

    try:
        asyncio.run(run())
        assert call(kweb2.app, "GET", "/help/")[0] == 200
        assert web_auth._state is None
    finally:
        web_auth.set_state(previous)
    assert "passphrase" not in capsys.readouterr().out.lower()
    assert not (tmp_path / "kospex.auth.env").exists()


def test_external_auth_hides_the_logout_button(external):
    status, _, body = call(kweb2.app, "GET", "/help/")
    assert status == 200
    assert b"/logout" not in body


def test_external_auth_keeps_the_host_check(external):
    assert call(kweb2.app, "GET", "/help/", {"host": "evil.example.com"})[0] == 400


def test_header_renders_in_a_replaced_template_env():
    env = Environment(loader=FileSystemLoader(Path(kweb2.__file__).parent / "templates"))
    html = env.get_template("_header.html").render()
    assert "/logout" not in html
    assert "/summary/" in html


def test_mounting_alone_does_not_disable_auth(kweb_auth):
    outer = Starlette(routes=[Mount("/kweb", app=kweb2.app)])
    status, headers, _ = call(outer, "GET", "/kweb/help/")
    assert status == 303
    assert headers["location"] == "/kweb/login?next=%2Fhelp%2F"
    assert call(outer, "GET", "/kweb/api/health")[0] == 401
    assert call(outer, "POST", "/kweb/api/health")[0] == 403
    assert not web_auth.external_auth()
