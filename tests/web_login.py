"""Log in to a running kweb, for the checks that drive a live server:
test_web_endpoints.py and manual/web_crawl.py.

An unauthenticated page answers 303 to /login, and a client that follows it gets
a 200. So the session here raises on any such redirect, and on any 401: neither
may ever count as a page that works.

Pytest prints arguments and, with -l, local variables. So the passphrase is held
as a Secret, and anything unexpected is replaced by a LoginFailed that carries
neither the original traceback nor its message.
"""
import os
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlsplit

import requests

from kospex.habitat_config import AUTH_FILE_NAME
from kospex.web_auth import (
    COOKIE_PREFIX,
    PASSPHRASE_VAR,
    AuthConfigError,
    load_auth_settings,
)

HOW_TO = (f"Set {PASSPHRASE_VAR} to the passphrase of the running kweb, "
          f"in the environment or in {AUTH_FILE_NAME} in your kospex home.")
TIMEOUT = 10  # seconds


class LoginFailed(Exception):
    """There is no usable session with the server."""


class Secret(str):
    """A string whose repr does not show it."""

    def __repr__(self):
        return "<hidden>"


def auth_file() -> Path:
    """The auth file under the user's own kospex home.

    Under pytest KOSPEX_HOME is a throwaway directory, so use the value
    conftest.py captured before replacing it.
    """
    conftest = sys.modules.get("conftest")
    if hasattr(conftest, "REAL_KOSPEX_HOME"):
        home = conftest.REAL_KOSPEX_HOME
    else:
        home = os.environ.get("KOSPEX_HOME")
    return Path(home or "~/kospex").expanduser() / AUTH_FILE_NAME


def configured_passphrase() -> Optional[str]:
    """KOSPEX_WEB_PASSPHRASE from the environment, then the auth file.

    Raises:
        LoginFailed: the auth file or a value in it is unusable.
    """
    try:
        # Only the passphrase: nothing else in the environment is this helper's
        # to validate.
        passphrase = load_auth_settings(auth_file(), {
            key: Secret(value) for key, value in os.environ.items()
            if key == PASSPHRASE_VAR
        }).passphrase
    except AuthConfigError as error:
        raise LoginFailed(str(error)) from None
    except Exception as error:
        raise LoginFailed(
            f"Cannot read the passphrase: {type(error).__name__}") from None
    return Secret(passphrase) if passphrase else None


def _is_login_url(url: str) -> bool:
    return urlsplit(url).path.endswith("/login")


def _refuse_lost_session(response, **kwargs):
    location = response.headers.get("location")
    to_login = response.is_redirect and _is_login_url(urljoin(response.url, location))
    if to_login or response.status_code == 401:
        raise LoginFailed(
            f"Not logged in: {response.url} answered {response.status_code}")


def _check_is_kweb(session: requests.Session, base_url: str) -> None:
    """Raise LoginFailed unless GET /health answers as kweb does.

    So the passphrase is never posted to whatever else is on that port.
    """
    try:
        response = session.get(base_url + "/health", allow_redirects=False,
                               timeout=TIMEOUT)
        body = response.json() if response.status_code == 200 else None
    except requests.exceptions.RequestException as error:
        if not isinstance(error, requests.exceptions.JSONDecodeError):
            raise LoginFailed(f"Cannot reach {base_url}: {error}") from None
        body = None
    except Exception as error:
        raise LoginFailed(
            f"Cannot reach {base_url}: {type(error).__name__}") from None
    if not isinstance(body, dict) or body.get("service") != "kospex-web":
        raise LoginFailed(
            f"{base_url}/health does not report \"service\": \"kospex-web\", "
            "so the passphrase was not sent. Is kweb running there?")


def logged_in_session(base_url: str, passphrase: Optional[str]) -> requests.Session:
    """A requests session logged in to the kweb at `base_url`.

    Before sending the passphrase, checks that GET /health reports
    "service": "kospex-web".

    Raises:
        LoginFailed: there is no passphrase, the server is not kweb, the login
            was not accepted, or, later, a request through the session was not
            authenticated.
    """
    if not passphrase:
        raise LoginFailed(f"No passphrase to log in with. {HOW_TO}")
    passphrase = Secret(passphrase)
    base_url = base_url.rstrip("/")
    session = requests.Session()
    _check_is_kweb(session, base_url)
    try:
        response = session.post(
            base_url + "/login",
            data={"passphrase": passphrase},
            headers={"Origin": base_url},
            allow_redirects=False,
            timeout=TIMEOUT,
        )
    except requests.exceptions.RequestException as error:
        raise LoginFailed(f"Cannot log in to {base_url}: {error}") from None
    except Exception as error:
        # Its message could hold the request body.
        raise LoginFailed(
            f"Cannot log in to {base_url}: {type(error).__name__}") from None
    # Only a redirect carrying the session cookie is a login. A 429 means
    # another attempt was in progress.
    cookie = response.headers.get("set-cookie", "")
    if response.status_code != 303 or not cookie.startswith(COOKIE_PREFIX):
        raise LoginFailed(
            f"Login to {base_url} was refused with {response.status_code}. {HOW_TO}")
    session.hooks["response"].append(_refuse_lost_session)
    return session
