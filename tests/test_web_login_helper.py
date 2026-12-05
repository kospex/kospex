"""tests/web_login.py, which logs the live-server checks into kweb. No server:
the HTTP transport is faked, so requests' own redirect and hook handling runs."""
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import conftest
import pytest
import requests

import kospex_utils as KospexUtils
import web_login
from web_login import LoginFailed, configured_passphrase, logged_in_session

BASE = "http://localhost:9999"
COOKIE = "kospex_session_9999=abc; HttpOnly; Path=/"
HEALTHY = (200, {"content-type": "application/json"},
           b'{"status": "healthy", "service": "kospex-web"}')


@pytest.fixture
def server(monkeypatch):
    """Fake transport. `routes` maps a path to (status, headers[, body]); `seen`
    records requests."""

    class Fake:
        routes = {"/login": (303, {"location": "/", "set-cookie": COOKIE}),
                  "/health": HEALTHY}
        seen = []

    def send(adapter, request, **kwargs):
        Fake.seen.append(request)
        status, headers, *body = Fake.routes.get(request.path_url, (200, {}))
        response = requests.Response()
        response.status_code = status
        response.headers.update(headers)
        response.url = request.url
        response.request = request
        response._content = body[0] if body else b""
        response._content_consumed = True
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return Fake


@pytest.mark.parametrize("passphrase", [None, ""])
def test_no_passphrase_raises(server, passphrase):
    with pytest.raises(LoginFailed, match="KOSPEX_WEB_PASSPHRASE"):
        logged_in_session(BASE, passphrase)
    assert server.seen == []


@pytest.mark.parametrize("status,headers", [
    (401, {}),
    (429, {}),
    (405, {}),  # a kweb with no login
    (200, {}),
    (303, {"location": "/"}),  # no session cookie
])
def test_rejected_passphrase_raises(server, status, headers):
    server.routes["/login"] = (status, headers)
    with pytest.raises(LoginFailed, match=str(status)):
        logged_in_session(BASE, "wrong-passphrase")


@pytest.mark.parametrize("health", [
    (404, {}),
    (200, {}),  # no body
    (200, {}, b"<html>not json</html>"),
    (200, {}, b'{"status": "healthy", "service": "something-else"}'),
    (200, {}, b'["kospex-web"]'),
    (500, {}, b'{"status": "healthy", "service": "kospex-web"}'),
    (303, {"location": "/login"}),
])
def test_passphrase_is_not_sent_unless_health_says_kospex_web(server, health):
    server.routes["/health"] = health
    with pytest.raises(LoginFailed, match="kospex-web"):
        logged_in_session(BASE, "a-passphrase")
    assert [request.method for request in server.seen] == ["GET"]


def test_unreachable_server_raises_login_failed(monkeypatch):
    def send(adapter, request, **kwargs):
        raise requests.exceptions.ConnectionError("refused")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    with pytest.raises(LoginFailed):
        logged_in_session(BASE, "a-passphrase")


def test_login_sends_origin(server):
    logged_in_session(BASE + "/", "a-passphrase")
    health, request = server.seen
    assert (health.method, health.url) == ("GET", BASE + "/health")
    assert "a-passphrase" not in str(health.headers) + str(health.body)
    assert request.method == "POST"
    assert request.url == BASE + "/login"
    assert request.headers["Origin"] == BASE
    assert request.body == "passphrase=a-passphrase"


@pytest.mark.parametrize("status,headers", [
    (303, {"location": "/login"}),
    (303, {"location": BASE + "/mounted/login"}),
    (401, {}),  # an /api/ request without a session
])
def test_later_redirect_to_login_raises(server, status, headers):
    session = logged_in_session(BASE, "a-passphrase")
    server.routes["/summary/"] = (status, headers)
    with pytest.raises(LoginFailed):
        session.get(BASE + "/summary/")


def test_other_responses_pass_through(server):
    session = logged_in_session(BASE, "a-passphrase")
    server.routes["/moved"] = (303, {"location": "/summary/"})
    server.routes["/missing"] = (404, {})
    assert session.get(BASE + "/moved").status_code == 200
    assert session.get(BASE + "/missing").status_code == 404


def test_passphrase_comes_from_env_then_real_home_file(monkeypatch, tmp_path):
    monkeypatch.setattr(conftest, "REAL_KOSPEX_HOME", str(tmp_path))
    monkeypatch.delenv("KOSPEX_WEB_PASSPHRASE", raising=False)
    assert configured_passphrase() is None

    auth_file = tmp_path / "kospex.auth.env"
    auth_file.write_text("KOSPEX_WEB_PASSPHRASE=from-the-file\n")
    auth_file.chmod(0o600)
    assert configured_passphrase() == "from-the-file"

    monkeypatch.setenv("KOSPEX_WEB_PASSPHRASE", "from-the-env")
    assert configured_passphrase() == "from-the-env"


def test_real_home_defaults_to_user_kospex(monkeypatch, tmp_path):
    monkeypatch.setattr(conftest, "REAL_KOSPEX_HOME", None)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert web_login.auth_file() == tmp_path / "kospex" / "kospex.auth.env"


def test_unusable_auth_file_raises_login_failed(monkeypatch, tmp_path):
    monkeypatch.setattr(conftest, "REAL_KOSPEX_HOME", str(tmp_path))
    monkeypatch.delenv("KOSPEX_WEB_PASSPHRASE", raising=False)
    auth_file = tmp_path / "kospex.auth.env"
    auth_file.write_text("KOSPEX_WEB_PASSPHRASE=short\n")
    auth_file.chmod(0o600)
    with pytest.raises(LoginFailed, match="at least"):
        configured_passphrase()


def test_short_api_token_in_env_is_ignored(monkeypatch, tmp_path):
    monkeypatch.setattr(conftest, "REAL_KOSPEX_HOME", str(tmp_path))
    monkeypatch.setenv("KOSPEX_API_TOKEN", "short")
    monkeypatch.delenv("KOSPEX_WEB_PASSPHRASE", raising=False)
    assert configured_passphrase() is None
    monkeypatch.setenv("KOSPEX_WEB_PASSPHRASE", "from-the-env")
    assert configured_passphrase() == "from-the-env"


def test_configured_passphrase_repr_is_hidden(monkeypatch):
    monkeypatch.setenv("KOSPEX_WEB_PASSPHRASE", SENTINEL)
    value = configured_passphrase()
    assert value == SENTINEL
    assert SENTINEL not in repr(value)
    assert SENTINEL not in repr({"passphrase": value})


# --- a failed login never shows the passphrase -------------------------------
# Pytest renders arguments and, with -l, local variables, so these run the real
# fixture and the real crawler in a child process and search everything printed.

TESTS = Path(__file__).resolve().parent
SENTINEL = "sentinel-passphrase-never-print-7f3a"

# Makes the login raise something the helper does not expect, with the request
# body (which holds the passphrase) in the message: the worst case.
BREAK_LOGIN = """
import requests

_send = requests.adapters.HTTPAdapter.send


def _broken(adapter, request, **kwargs):
    if request.method == "POST":
        raise RuntimeError(request.body)
    return _send(adapter, request, **kwargs)


requests.adapters.HTTPAdapter.send = _broken
"""


@pytest.fixture
def refusing_server():
    """A real server that is healthy and refuses every login."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"status": "healthy", "service": "kospex-web"}'
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            self._answer(401)

        def _answer(self, status):
            self.send_response(status)
            self.send_header("content-length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def _child(args, tmp_path):
    """Run Python with the sentinel as the configured passphrase."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("CI", "SKIP_WEB_TESTS", "PYTEST_ADDOPTS", "KOSPEX_DB")}
    env["KOSPEX_WEB_PASSPHRASE"] = SENTINEL
    env["KOSPEX_HOME"] = str(tmp_path)
    env["PYTHONPATH"] = os.pathsep.join([str(TESTS.parent / "src"), str(tmp_path)])
    result = subprocess.run(
        [sys.executable, *args], env=env, cwd=TESTS.parent, timeout=120,
        capture_output=True, **KospexUtils.SUBPROCESS_TEXT)
    return result.returncode, result.stdout + result.stderr


@pytest.mark.parametrize("failure", [None, RuntimeError], ids=["refused", "unexpected"])
def test_helper_traceback_with_locals_hides_passphrase(server, monkeypatch, failure):
    """Without the fixture's pytrace=False: the helper's own frames, as pytest
    would render them."""
    server.routes["/login"] = (401, {})
    if failure:
        def send(adapter, request, **kwargs):
            raise failure(request.body)

        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    with pytest.raises(LoginFailed) as caught:
        logged_in_session(BASE, str(SENTINEL))
    # Drop this test's own frame, whose source is not the helper's.
    caught.traceback = caught.traceback[1:]
    rendered = str(caught.getrepr(showlocals=True, style="long", funcargs=True))
    leaked = SENTINEL in rendered
    assert not leaked


@pytest.mark.parametrize("break_login", [False, True], ids=["refused", "unexpected"])
def test_web_fixture_failure_hides_passphrase(refusing_server, tmp_path, break_login):
    plugin = (BREAK_LOGIN if break_login else "") + f"""

def pytest_collection_modifyitems(items):
    for item in items:
        if item.module.__name__ == "test_web_endpoints":
            item.module.BASE_URL = "{refusing_server}"
"""
    (tmp_path / "leakplugin.py").write_text(plugin)
    code, output = _child(
        ["-m", "pytest", "-p", "leakplugin", "-p", "no:cacheprovider",
         "--tb=long", "-l", "-vv", "-k", "test_404_handling",
         str(TESTS / "test_web_endpoints.py")], tmp_path)
    leaked = SENTINEL in output
    # Not `assert SENTINEL not in output`: the message would be the whole output.
    assert code == 1, output
    assert "the login failed" in output
    assert not leaked


@pytest.mark.parametrize("break_login", [False, True], ids=["refused", "unexpected"])
def test_crawler_failure_hides_passphrase(refusing_server, tmp_path, break_login):
    script = (BREAK_LOGIN if break_login else "") + f"""
import runpy, sys
sys.argv = ["web_crawl.py", "--base-url", "{refusing_server}"]
runpy.run_path({str(TESTS / "manual" / "web_crawl.py")!r}, run_name="__main__")
"""
    (tmp_path / "run_crawl.py").write_text(script)
    code, output = _child([str(tmp_path / "run_crawl.py")], tmp_path)
    leaked = SENTINEL in output
    assert code == 1, output
    assert "log in" in output.lower() or "login" in output.lower()
    assert not leaked
