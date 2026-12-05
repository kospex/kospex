"""Shared test fixtures.

Kospex resolves paths through the HabitatConfig singleton, and until #466
KospexUtils.init() also wrote several KOSPEX_* vars straight to os.environ (not
via monkeypatch). Both leak across tests: a test that constructs Kospex with a
throwaway KOSPEX_HOME can leave the singleton (and, before #466, the env)
pointing at a now-deleted tmpdir, breaking a later test's DB-path resolution.
init() no longer exports path variables, but a test may still set them, so the
guards below stay.

This autouse fixture isolates those globals for every test: it snapshots and
restores the KOSPEX_* env vars and resets the singleton before and after each
test, so tests can't pollute one another regardless of run order.
"""
import atexit
import os
import shutil
import sqlite3
import sys
import tempfile

import pytest


# --- SQLite floor ------------------------------------------------------------
# kospex runs on whatever SQLite the user's Python was built with, and a
# distro-packaged Python uses the system library: 3.26 on RHEL 8, 3.34 on
# RHEL 9, 3.37 on Ubuntu 22.04. Those releases never raise it. A developer
# machine or CI runner usually has 3.45+, so a query using a newer function
# passes every test here and fails for the user -- `unixepoch()` (3.38) did
# exactly that.
#
# Every connection opened during the tests gets an authorizer that refuses
# each function newer than the floor. The authorizer runs when a statement is
# compiled, as a genuinely missing function fails, so a query over an empty
# table is caught too. The suite then fails wherever production SQL uses one,
# on any machine. Syntax (RETURNING, ->>, RIGHT JOIN, DROP COLUMN) is not
# covered: only function calls reach the authorizer.
#
# To use one of these functions, raise the floor deliberately: remove it here
# and say which platforms stop being supported.
SQLITE_FLOOR = "3.26"
_FUNCTIONS_NEWER_THAN_FLOOR = {
    "iif": "3.32",
    "ceil": "3.35", "ceiling": "3.35", "floor": "3.35", "trunc": "3.35",
    "ln": "3.35", "log": "3.35", "log2": "3.35", "log10": "3.35",
    "exp": "3.35", "pow": "3.35", "power": "3.35", "sqrt": "3.35",
    "mod": "3.35", "pi": "3.35",
    "unixepoch": "3.38", "format": "3.38",
    "unhex": "3.41",
    "octet_length": "3.43", "timediff": "3.43",
    "concat": "3.44", "concat_ws": "3.44", "string_agg": "3.44",
}


def _refuse_functions_newer_than_floor(action, arg1, arg2, db_name, trigger):
    if action == sqlite3.SQLITE_FUNCTION:
        since = _FUNCTIONS_NEWER_THAN_FLOOR.get((arg2 or "").lower())
        if since:
            # SQLite's own error is only "not authorized to use function: X";
            # this lands in the failing test's captured stderr.
            print(f"SQL function {arg2}() needs SQLite {since}; kospex supports "
                  f"SQLite {SQLITE_FLOOR}+ (see tests/conftest.py)", file=sys.stderr)
            return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


_real_connect = sqlite3.connect


def _connect_at_floor(*args, **kwargs):
    conn = _real_connect(*args, **kwargs)
    conn.set_authorizer(_refuse_functions_newer_than_floor)
    return conn


# Patched at conftest import, before any test module imports kospex, so every
# connection -- sqlite_utils' included -- goes through it.
sqlite3.connect = _connect_at_floor


_KOSPEX_ENV_KEYS = (
    "KOSPEX_HOME", "KOSPEX_DB", "KOSPEX_CONFIG", "KOSPEX_CODE", "KOSPEX_LOGS",
    "KOSPEX_DUCKDB", "KOSPEX_STAGING", "KOSPEX_KRUNNER", "KOSPEX_ASSESSMENTS",
)


# Captured at conftest import time. pytest imports conftest.py BEFORE the test
# modules, so this snapshot is the pristine shell environment — before any test
# module's imports run kospex construction. (Importing some modules, e.g.
# `import kgit`, runs a module-level `Kospex()` that writes KOSPEX_* straight to
# os.environ at import time; a per-test snapshot taken during setup would already
# contain that leak and perpetuate it across the whole session.) Restoring to
# this pristine snapshot around every test undoes both import-time and per-test
# leaks.
_PRISTINE_ENV = {k: os.environ.get(k) for k in _KOSPEX_ENV_KEYS}

# Except KOSPEX_DB, which no test inherits from the shell. HabitatConfig checks
# it before KOSPEX_HOME, so a test that points KOSPEX_HOME at tmp_path would
# still open the DB the shell names. Two tests rewind their DB by deleting
# every schema_migrations row: with KOSPEX_DB exported, that was the real one.
_PRISTINE_ENV["KOSPEX_DB"] = None

# Nor KOSPEX_HOME. Unset, kospex falls back to ~/kospex, and before #466 importing
# kospex_cli or kgit wrote KOSPEX_DB=~/kospex/kospex.db into os.environ, so a test
# that imported first and set KOSPEX_HOME second opened the real DB.
# Every test starts from a throwaway home instead, set now so that imports during
# collection use it too.
#
# The user's own value is kept for web_login.py, which reads the passphrase of
# a running kweb from their auth file.
REAL_KOSPEX_HOME = os.environ.get("KOSPEX_HOME")
_THROWAWAY_HOME = tempfile.mkdtemp(prefix="kospex-tests-home-")
atexit.register(shutil.rmtree, _THROWAWAY_HOME, ignore_errors=True)
_PRISTINE_ENV["KOSPEX_HOME"] = _THROWAWAY_HOME
os.environ["KOSPEX_HOME"] = _THROWAWAY_HOME
os.environ.pop("KOSPEX_DB", None)


def _reset_habitat_singleton():
    try:
        from kospex.habitat_config import HabitatConfig
        HabitatConfig.reset_instance()
    except Exception:
        pass


def _restore_pristine_env():
    for k in _KOSPEX_ENV_KEYS:
        v = _PRISTINE_ENV[k]
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture(autouse=True)
def _isolate_kospex_globals():
    _restore_pristine_env()
    _reset_habitat_singleton()
    yield
    _restore_pristine_env()
    _reset_habitat_singleton()


# --- kweb authentication -----------------------------------------------------
# Every kweb route needs a login. Tests that drive kweb2.app use these rather
# than bypass the middleware.
TEST_PASSPHRASE = "test-passphrase-1"
TEST_API_TOKEN = "t" * 32


@pytest.fixture(autouse=True)
def _isolate_kweb_auth():
    """Undo a test's change to kweb's auth state or external-auth flag, such as
    the state kweb2.lifespan() builds. Only once something has imported it."""
    web_auth = sys.modules.get("kospex.web_auth")
    saved = (web_auth._state, web_auth._external_auth) if web_auth else None
    yield
    web_auth = sys.modules.get("kospex.web_auth")
    if web_auth:
        web_auth._state, web_auth._external_auth = saved or (None, False)


@pytest.fixture
def kweb_auth():
    """kweb's auth state with a known passphrase and API token; restored after."""
    from kospex import web_auth
    previous = web_auth._state
    state = web_auth.AuthState(
        settings=web_auth.AuthSettings(passphrase=TEST_PASSPHRASE, api_token=TEST_API_TOKEN))
    web_auth.set_state(state)
    yield state
    web_auth.set_state(previous)


@pytest.fixture
def kweb_cookie(kweb_auth):
    """A Cookie header with a valid session, for asgi_helpers.call()'s default Host."""
    return {"cookie": f"kospex_session_8000={kweb_auth.sessions.create()}"}
