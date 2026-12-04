"""tests/web_login.py, which logs the live-server checks into kweb. No server:
the HTTP transport is faked, so requests' own redirect and hook handling runs."""
import conftest
import pytest
import requests

import web_login
from web_login import LoginFailed, configured_passphrase, logged_in_session

BASE = "http://localhost:9999"
COOKIE = "kospex_session_9999=abc; HttpOnly; Path=/"


@pytest.fixture
def server(monkeypatch):
    """Fake transport. `routes` maps a path to (status, headers); `seen` records requests."""

    class Fake:
        routes = {"/login": (303, {"location": "/", "set-cookie": COOKIE})}
        seen = []

    def send(adapter, request, **kwargs):
        Fake.seen.append(request)
        status, headers = Fake.routes.get(request.path_url, (200, {}))
        response = requests.Response()
        response.status_code = status
        response.headers.update(headers)
        response.url = request.url
        response.request = request
        response._content = b""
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


def test_unreachable_server_raises_login_failed(monkeypatch):
    def send(adapter, request, **kwargs):
        raise requests.exceptions.ConnectionError("refused")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    with pytest.raises(LoginFailed):
        logged_in_session(BASE, "a-passphrase")


def test_login_sends_origin(server):
    logged_in_session(BASE + "/", "a-passphrase")
    (request,) = server.seen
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
