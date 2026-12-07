"""Settings for kweb's single-user authentication.

KOSPEX_WEB_PASSPHRASE and KOSPEX_API_TOKEN come from the environment, then from
$KOSPEX_HOME/kospex.auth.env. Values from that file are never put into the
environment, and no configured secret is printed, logged or named in an error.

Design: changes/202612-kweb-single-user-auth.md
"""
import hmac
import json
import os
import secrets
import shlex
import stat
import threading
import time
from urllib.parse import quote
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, MutableMapping, Optional

# The function Starlette's router matches routes with, so the path checked
# here is the one that gets routed, mounted or not.
from starlette._utils import get_route_path
from starlette.datastructures import Headers
from starlette.requests import cookie_parser

from kospex.habitat_config import AUTH_FILE_NAME, HabitatConfig, read_env_file

PASSPHRASE_VAR = "KOSPEX_WEB_PASSPHRASE"
API_TOKEN_VAR = "KOSPEX_API_TOKEN"
MIN_PASSPHRASE_LENGTH = 8
MIN_API_TOKEN_LENGTH = 32

# Carries a generated passphrase from a server's parent process to its reload
# child. Private: the child removes it as it reads it.
HANDOVER_VAR = "_KOSPEX_WEB_GENERATED_PASSPHRASE"

DEFAULT_AUTH_ENV = """\
# kospex authentication settings. Keep this file private (chmod 600).
# Values are plain text: do not reuse a password from somewhere else.
#
# Passphrase for the kweb login, at least 8 characters.
# If unset, kweb prints a new one each time it starts.
# KOSPEX_WEB_PASSPHRASE=
#
# Bearer token for kweb /api/ requests, at least 32 characters. Generate one with:
#   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# KOSPEX_API_TOKEN=
"""


class AuthConfigError(Exception):
    """The authentication settings cannot be used, so the server must not start."""


@dataclass(frozen=True)
class AuthSettings:
    # repr=False keeps the secrets out of tracebacks and debug output.
    passphrase: Optional[str] = field(repr=False)
    api_token: Optional[str] = field(repr=False)


def ensure_auth_file(path: Path) -> bool:
    """Create the commented auth file, mode 600, if there is none.

    An existing file is left as it is, content and permissions. Returns True if
    this call created it. Any other OSError is the caller's to handle.
    """
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(DEFAULT_AUTH_ENV)
    return True


def _read_auth_file(path: Path) -> dict:
    """The auth file's values, or {} when there is no file.

    Raises:
        AuthConfigError: the file is not a regular file, group or others have
            access to it, or it cannot be read.
    """
    try:
        try:
            info = os.stat(path)
        except FileNotFoundError:
            return {}
        # python-dotenv reads anything that is not a file as empty.
        if not stat.S_ISREG(info.st_mode):
            raise AuthConfigError(f"{path} is not a regular file")
        if os.name != "nt" and stat.S_IMODE(info.st_mode) & 0o077:
            raise AuthConfigError(
                f"{path} is accessible to other users. "
                f"Run: chmod 600 {shlex.quote(str(path))}")
        # No ${VAR} substitution: a secret is read exactly as written.
        return read_env_file(path, interpolate=False)
    except OSError as error:
        raise AuthConfigError(f"Cannot read {path}: {error.strerror}") from None
    except UnicodeDecodeError:
        # Not chained: the exception holds the file's bytes.
        raise AuthConfigError(f"Cannot read {path}: it is not UTF-8 text") from None


def load_auth_settings(path: Path, environ: Mapping) -> AuthSettings:
    """The configured settings: environment, then the auth file.

    Values are stripped and an empty one counts as unset.

    Raises:
        AuthConfigError: the file is unusable, or a value is too short.
    """
    file_values = _read_auth_file(path)

    def value_of(name: str, minimum: int) -> Optional[str]:
        value = (environ.get(name) or "").strip()
        if not value:
            value = (file_values.get(name) or "").strip()
        if not value:
            return None
        if len(value) < minimum:
            raise AuthConfigError(
                f"{name} must be at least {minimum} characters "
                f"(set in the environment or {path})")
        return value

    return AuthSettings(
        passphrase=value_of(PASSPHRASE_VAR, MIN_PASSPHRASE_LENGTH),
        api_token=value_of(API_TOKEN_VAR, MIN_API_TOKEN_LENGTH),
    )


def _generate_passphrase(path: Path) -> str:
    """A new passphrase, shown on the console only: never through a logger."""
    passphrase = secrets.token_urlsafe(16)
    print("No passphrase configured. For this run only:\n"
          f"    {passphrase}\n"
          f"To set your own, edit {path}", flush=True)
    return passphrase


def resolve_settings(path: Path, environ: MutableMapping) -> AuthSettings:
    """The settings the running app uses: the passphrase is never None.

    A configured passphrase wins, then one handed over by a parent process, and
    otherwise one is generated and printed. HANDOVER_VAR is always removed, and
    a handed-over value shorter than MIN_PASSPHRASE_LENGTH is ignored.
    """
    handed_over = (environ.pop(HANDOVER_VAR, None) or "").strip()
    if len(handed_over) < MIN_PASSPHRASE_LENGTH:
        handed_over = None
    settings = load_auth_settings(path, environ)
    if settings.passphrase:
        return settings
    return AuthSettings(
        passphrase=handed_over or _generate_passphrase(path),
        api_token=settings.api_token,
    )


def prepare_for_server(path: Path, environ: MutableMapping) -> None:
    """Check the settings before a server starts, in its parent process.

    With no passphrase configured, generate and print one here and hand it over
    in `environ`, so a reload child keeps the same one.

    Raises:
        AuthConfigError: see load_auth_settings().
    """
    if not load_auth_settings(path, environ).passphrase:
        environ[HANDOVER_VAR] = _generate_passphrase(path)


# --- sessions ----------------------------------------------------------------

COOKIE_PREFIX = "kospex_session_"
SESSION_SECONDS = 8 * 3600
_DEFAULT_PORTS = {"http": "80", "https": "443"}


def cookie_name(scope) -> str:
    """The session cookie's name: COOKIE_PREFIX and the port in the Host header.

    Browsers share cookies across ports, so each kweb needs its own name. With
    no port in Host, or one that is not all ASCII digits, the scheme's default
    (80 or 443) is used.
    """
    host = Headers(scope=scope).get("host", "")
    if host.startswith("["):  # IPv6 literal: [::1]:8000
        _, _, rest = host.partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    else:
        _, _, port = host.rpartition(":")
    if not (port.isascii() and port.isdigit()):
        port = _DEFAULT_PORTS.get(scope.get("scheme"), "80")
    return COOKIE_PREFIX + port


class SessionStore:
    """Session tokens held in memory, each valid for `ttl` seconds after login.

    Use does not extend a session. Thread safe: logins run in the threadpool
    while the middleware checks tokens on the event loop.
    """

    def __init__(self, ttl: int = SESSION_SECONDS, clock: Callable[[], float] = time.time):
        self._ttl = ttl
        self._clock = clock
        self._sessions: dict[str, float] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        """A new session token. Expired sessions are dropped as it is added."""
        token = secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            for expired in [t for t, expiry in self._sessions.items() if expiry <= now]:
                del self._sessions[expired]
            self._sessions[token] = now + self._ttl
        return token

    def valid(self, token: Optional[str]) -> bool:
        if not token or not isinstance(token, str):
            return False
        with self._lock:
            expiry = self._sessions.get(token)
            if expiry is None:
                return False
            if self._clock() >= expiry:
                del self._sessions[token]
                return False
            return True

    def remove(self, token: Optional[str]) -> None:
        if not token:
            return
        with self._lock:
            self._sessions.pop(token, None)


def _same(given: str, expected: str) -> bool:
    """Constant-time equality, on UTF-8 bytes: given str, compare_digest raises
    TypeError on non-ASCII text."""
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


@dataclass
class AuthState:
    """What the running app checks requests against."""
    settings: AuthSettings
    sessions: SessionStore = field(default_factory=SessionStore, repr=False)

    def check_passphrase(self, value: str) -> bool:
        """True if `value`, stripped, is the configured passphrase."""
        expected = self.settings.passphrase
        value = (value or "").strip()
        if not expected or not value:
            return False
        return _same(value, expected)

    def check_bearer(self, header: Optional[str]) -> bool:
        """True if an Authorization header carries the configured API token.

        Always False when no API token is configured. The scheme is matched
        without regard to case.
        """
        expected = self.settings.api_token
        if not expected or not header:
            return False
        scheme, _, token = header.strip().partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token:
            return False
        return _same(token, expected)


_state: Optional[AuthState] = None
_state_lock = threading.Lock()


def get_state() -> AuthState:
    """The app's auth state, built from the settings on first use.

    Raises:
        AuthConfigError: see resolve_settings().
    """
    global _state
    with _state_lock:
        if _state is None:
            settings = resolve_settings(HabitatConfig.get_instance().auth_file, os.environ)
            _state = AuthState(settings=settings)
        return _state


def set_state(state: Optional[AuthState]) -> None:
    """Replace the auth state. None means it is built again on next use."""
    global _state
    with _state_lock:
        _state = state


# --- embedding applications --------------------------------------------------

_external_auth = False


def use_external_auth() -> None:
    """Hand access control to the application kweb is mounted in.

    kweb's login, sessions and Origin checks then pass every request, /login
    and /logout are 404, and no passphrase is read or generated. The Host check
    stays. Code only: no setting turns this on, and mounting kweb does not.
    The host application is then responsible for authentication and for
    protecting writes.
    """
    global _external_auth
    _external_auth = True


def external_auth() -> bool:
    return _external_auth


# --- enforcement -------------------------------------------------------------

PUBLIC_PATHS = frozenset({"/login", "/health"})
PUBLIC_PREFIXES = ("/static/",)
API_PREFIX = "/api/"
# Any other method needs a matching Origin unless it is a bearer request to
# /api/. Listing the safe ones means an unexpected method is refused.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


NEXT_MAX_LENGTH = 2000


def safe_next(value: Optional[str]) -> Optional[str]:
    """`value` if it is a local path kweb may send a user to after login, else None.

    Only a single-slash path is accepted (CWE-601): not `//host`, not a scheme,
    not a backslash (browsers treat `\\` as `/`). Printable ASCII only, so no
    CR or LF can reach a header (CWE-113). The login pages are refused so a
    login cannot bounce back to itself. None for an empty value too: the caller
    decides which of the two is worth logging.
    """
    if not value or len(value) > NEXT_MAX_LENGTH:
        return None
    if not all(32 < ord(c) < 127 for c in value) or "\\" in value:
        return None
    if not value.startswith("/") or value.startswith("//"):
        return None
    path = value.split("?", 1)[0].split("#", 1)[0].lower()
    if path.rstrip("/") in ("/login", "/logout"):
        return None
    return value


def login_url(scope) -> str:
    """/login, with the page just asked for as `next` when a browser can return to it."""
    root = scope.get("root_path", "")
    if scope["method"] != "GET":
        return root + "/login"
    target = quote(get_route_path(scope), safe="/%:@!$&'()*+,;=-._~")
    query = scope.get("query_string", b"").decode("latin-1")
    if query:
        target += "?" + query
    target = safe_next(target)
    if target is None:
        return root + "/login"
    return root + "/login?next=" + quote(target, safe="")


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


async def _send_json(send, status: int, body: dict, extra_headers=()) -> None:
    content = json.dumps(body).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"),
                    (b"content-length", str(len(content)).encode()),
                    *extra_headers],
    })
    await send({"type": "http.response.body", "body": content})


async def _redirect(send, location: str) -> None:
    await send({
        "type": "http.response.start",
        "status": 303,
        "headers": [(b"location", location.encode("latin-1")),
                    (b"content-length", b"0")],
    })
    await send({"type": "http.response.body", "body": b""})


class AuthMiddleware:
    """Refuse every request without a session, or a bearer token on /api/.

    Deny by default: only PUBLIC_PATHS and PUBLIC_PREFIXES pass without
    credentials, so a new route is protected without being listed. Requests
    other than GET, HEAD and OPTIONS also need an Origin header matching the
    request's own scheme and Host (CWE-352), public paths included, unless they
    are bearer requests to /api/. Add it inside the Host check, so that runs
    first.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            # kweb serves no websockets: close rather than pass unchecked.
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        if external_auth():
            await self.app(scope, receive, send)
            return

        state = get_state()
        headers = Headers(scope=scope)
        path = get_route_path(scope)
        api = path.startswith(API_PREFIX)
        bearer = api and state.check_bearer(headers.get("authorization"))

        # Before the public pass: POST /login is checked too.
        if scope["method"] not in SAFE_METHODS and not bearer:
            expected = f"{scope.get('scheme', 'http')}://{headers.get('host', '')}"
            if headers.get("origin", "").lower() != expected.lower():
                await _send_json(send, 403, {"error": "forbidden"})
                return

        if is_public(path) or bearer:
            await self.app(scope, receive, send)
            return
        token = cookie_parser(headers.get("cookie", "")).get(cookie_name(scope))
        if state.sessions.valid(token):
            await self.app(scope, receive, send)
            return
        if api:
            await _send_json(send, 401, {"error": "unauthorized"},
                             [(b"www-authenticate", b"Bearer")])
        else:
            await _redirect(send, login_url(scope))
