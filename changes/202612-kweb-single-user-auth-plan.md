# kweb Single-User Authentication Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put a single-user passphrase login in front of kweb, with a bearer token for `/api/`.

**Architecture:** All logic lives in a new `src/kospex/web_auth.py`: settings, in-memory sessions and a pure ASGI middleware that denies by default. `kweb2.py` adds the middleware and three routes (`GET /login`, `POST /login`, `POST /logout`).

**Tech Stack:** Python 3.12, FastAPI 0.146, Starlette, Jinja2, pytest. **No new dependency.**

**Spec:** `changes/202612-kweb-single-user-auth.md`

## Global Constraints

- Work in a worktree on a feature branch. Run tests as `PYTHONPATH=$PWD/src pytest`.
- Settings: `KOSPEX_WEB_PASSPHRASE`, `KOSPEX_API_TOKEN`. Environment, then `$KOSPEX_HOME/kospex.auth.env`. Auth file values never enter `os.environ`.
- Minimum lengths: passphrase 8, API token 32. Values are stripped; empty means unset.
- Generated passphrase: `secrets.token_urlsafe(16)`. Printed with `print`, never logged. Configured secrets are never printed or logged.
- Session token: `secrets.token_urlsafe(32)`. Cookie `kospex_session_<port>` (port from the `Host` header, else 80 or 443), `HttpOnly`, `SameSite=Strict`, `Path=/`, not `Secure`. Expires 8 hours after login, not extended.
- Comparisons: `hmac.compare_digest` on UTF-8 bytes.
- Public: `/login`, `/health`, `/static/…` only. Bearer works on `/api/` only.
- Embedding applications opt out with `kweb2.use_external_auth()`, in code only: no environment variable or file setting, and never by detecting a mount. Spec section "Embedding applications".
- Route handlers are plain `def` (`tests/test_kweb_threadpool.py` enforces it).
- No mention of any other product, customer or private repository in code, docs or commits.

## Review Focus

1. A live test or crawl that is not logged in follows the `303` to a `200` login page and passes. It must fail (Task 4).
2. kweb opened as `localhost:8000` or `127.0.0.1:8000`: login works on both, because `Origin` is compared with that request's `Host` (Task 2).
3. A passphrase pasted with a trailing space or newline still logs in (Task 2).
4. An auth file that is unreadable, not UTF-8, or a directory: a one-line error naming the file, no traceback (Task 1).
5. A non-ASCII passphrase, or a non-ASCII or garbage `Authorization` header or cookie: refused or accepted correctly, never a 500 (Task 2).

---

### Task 1: Settings and the auth file

**Files:**
- Create: `src/kospex/web_auth.py`, `tests/test_web_auth_settings.py`
- Modify: `src/kospex/habitat_config.py` (add `auth_file` property), `src/kospex_utils.py` (`init()`, around line 117-130)

**Interfaces — Produces:**
```python
AUTH_FILE_NAME = "kospex.auth.env"
DEFAULT_AUTH_ENV: str                       # exact text from the spec, "Creating the file"
HANDOVER_VAR = "_KOSPEX_WEB_GENERATED_PASSPHRASE"
class AuthConfigError(Exception): ...
@dataclass(frozen=True)
class AuthSettings:
    passphrase: str | None
    api_token: str | None
def ensure_auth_file(path: Path) -> bool                      # True if it created it; OSError propagates
def load_auth_settings(path: Path, environ: Mapping) -> AuthSettings
def resolve_settings(path: Path, environ: MutableMapping) -> AuthSettings   # passphrase never None
def prepare_for_server(path: Path, environ: MutableMapping) -> None
HabitatConfig.auth_file -> Path             # self.home / AUTH_FILE_NAME
```

- [ ] **Step 1: Write failing tests**

```python
def test_creates_a_commented_file_with_mode_600      # st_mode & 0o777 == 0o600; every non-blank line starts "#"
def test_never_overwrites_or_repermissions           # existing 0o400 file: returns False, content and mode unchanged
def test_environment_beats_the_file
def test_empty_environment_value_falls_back_to_file
def test_values_are_stripped_and_empty_is_unset
def test_export_prefix_and_quotes_are_parsed
def test_file_values_are_not_put_in_os_environ
def test_group_or_other_access_is_refused            # parametrize 0o640, 0o604, 0o644; "chmod 600" in message
def test_400_is_accepted
def test_unreadable_file_is_a_config_error           # parametrize mode 0o000, bytes b"\xff\xfe", a directory; path in message
def test_short_passphrase_and_token_are_refused      # "1234567" and "x"*31 raise; 8 and 32 pass; value NOT in message
def test_resolve_generates_and_prints_with_the_file_path(capsys)   # len == 22
def test_resolve_prints_nothing_when_configured(capsys)
def test_handover_is_used_silently_and_removed_from_environ(capsys)
def test_configured_passphrase_beats_handover
def test_prepare_for_server_prints_once_and_sets_handover(capsys)
def test_prepare_for_server_sets_nothing_when_configured
def test_init_creates_the_file_in_an_existing_home   # monkeypatch KOSPEX_HOME; HabitatConfig.reset_instance()
def test_init_warns_and_continues_if_it_cannot       # ensure_auth_file raising OSError -> init_status["warnings"]
def test_init_without_create_directories_creates_nothing
```

Skip the permission tests on Windows, and the `0o000` case when running as root.

- [ ] **Step 2:** `PYTHONPATH=$PWD/src pytest tests/test_web_auth_settings.py` — FAIL, no module `kospex.web_auth`.

- [ ] **Step 3: Implement.**
  - `ensure_auth_file`: `os.open(path, O_WRONLY | O_CREAT | O_EXCL, 0o600)`; `FileExistsError` returns False.
  - `load_auth_settings`: parse with `read_env_file` from `kospex.habitat_config`; a missing file is not an error.
  - `resolve_settings` pops `HANDOVER_VAR` always, and generates only if neither it nor a configured value exists. It prints, with `flush=True`:

    ```
    No passphrase configured. For this run only:
        {passphrase}
    To set your own, edit {path}
    ```
  - `prepare_for_server` prints the same and sets `environ[HANDOVER_VAR]` when nothing is configured.
  - In `init()`: when `create_directories` and the home is a directory, call `ensure_auth_file`, importing inside the function body. Append to `directories_created` or `warnings`.

- [ ] **Step 4:** Run the tests — PASS.
- [ ] **Step 5:** Commit `feat(kweb): auth settings and kospex.auth.env`.

---

### Task 2: Sessions, enforcement, login and logout

**Files:**
- Modify: `src/kospex/web_auth.py`, `src/kweb2.py` (lifespan, middleware at line 166, new routes), `src/templates/_header.html`, `tests/conftest.py`
- Create: `src/templates/login.html`, `tests/asgi_helpers.py`, `tests/test_web_auth.py`
- Modify as needed: existing tests that drive `kweb2.app`

**Interfaces:**
- Consumes: Task 1.
- Produces:
```python
COOKIE_PREFIX = "kospex_session_"
def cookie_name(scope) -> str              # prefix + Host port; scheme default if absent or not digits
SESSION_SECONDS = 8 * 3600
class SessionStore:
    def __init__(self, ttl: int = SESSION_SECONDS, clock: Callable[[], float] = time.time)
    def create(self) -> str                   # also drops expired entries
    def valid(self, token: str | None) -> bool
    def remove(self, token: str | None) -> None
class AuthState:                              # fields: settings: AuthSettings, sessions: SessionStore
    def check_passphrase(self, value: str) -> bool     # strips value
    def check_bearer(self, header: str | None) -> bool # False if no api_token; scheme case-insensitive
def get_state() -> AuthState                  # lazily builds from resolve_settings(config.auth_file, os.environ)
def set_state(state: AuthState | None) -> None
class AuthMiddleware: ...                     # pure ASGI: __init__(self, app)
def use_external_auth() -> None               # host app owns access; kweb2 imports and re-exports it
def external_auth() -> bool
# tests/asgi_helpers.py
def call(app, method, path, headers: dict | None = None, body: bytes = b"") -> tuple[int, Headers, bytes]
# tests/conftest.py fixtures
kweb_auth      # set_state() with passphrase "test-passphrase-1", token "t"*32; restores after
kweb_cookie    # {"cookie": "kospex_session_8000=<valid token>"}, matching call()'s default Host
```

Drive the app with raw ASGI calls, as `tests/test_kweb_trusted_host.py` does. `call` sends `Host: localhost:8000` unless overridden.

- [ ] **Step 1: Write failing tests**

```python
def test_every_route_refuses_without_credentials(kweb_auth)
    # walk kweb2.app.routes; fill each {param} with "x"; for each route and method (skip HEAD, OPTIONS)
    # except PUBLIC = {"/login", "/health"} and the static mount:
    #   GET /api/...  -> 401, content-type application/json
    #   GET other     -> 303, location "/login"
    #   unsafe method -> 403 (no Origin)
    # assert "/docs", "/openapi.json" and at least 60 routes were checked
def test_public_paths_need_nothing                    # /login 200, /health 200, an existing /static file 200
def test_session_cookie_opens_pages_and_api
def test_cookie_name_follows_the_host_port            # parametrize localhost:8037, localhost, [::1]:8000, "localhost:x"
def test_two_ports_keep_separate_sessions             # login on 8000 and 8037; both cookies sent; each accepted
def test_made_up_cookie_is_refused                    # parametrize "nope", "", "é", "a;b=c"
def test_session_expires_after_8_hours                # fake clock: valid at ttl-1, invalid at ttl
def test_bearer_opens_api_only                        # /api/health 200; /help/ 303
def test_bad_bearer_is_401                            # parametrize wrong token, "Basic x", "Bearer", non-ASCII bytes
def test_bearer_off_when_no_token_configured
def test_login_sets_the_cookie_and_redirects_home     # 303 "/", name ends _8000, HttpOnly, samesite=strict, Path=/, no Secure
def test_login_wrong_passphrase_is_401_and_delayed    # monkeypatch time.sleep, assert called with 1
def test_login_accepts_surrounding_whitespace
def test_login_non_ascii_passphrase                   # configured "pässword-1": right 303, wrong 401
def test_login_without_a_passphrase_field_is_401
def test_logout_removes_the_session                   # same cookie refused afterwards
def test_origin_must_match                            # POST /login: missing, "null", "http://localhost:9999",
                                                      # "https://localhost:8000", "http://evil.example.com" -> 403
def test_origin_matches_either_loopback_name          # Host/Origin pairs localhost:8000 and 127.0.0.1:8000
def test_bearer_post_needs_no_origin                  # POST /api/health with bearer -> 405, not 403
def test_bad_host_is_rejected_before_auth             # Host evil.example.com -> 400
def test_nothing_secret_is_logged(caplog)             # passphrase and token absent after login attempts
def test_pages_show_a_logout_button
def test_external_auth_opens_routes                   # /help/ 200 and /api/health 200 with no credentials
def test_external_auth_skips_origin_check             # POST /api/health with no Origin -> 405
def test_external_auth_has_no_login_or_logout         # GET/POST /login and POST /logout -> 404
def test_external_auth_reads_and_generates_nothing(capsys)   # run lifespan; resolve_settings patched to raise
def test_external_auth_hides_the_logout_button
def test_external_auth_keeps_the_host_check           # Host evil.example.com -> 400
def test_header_renders_in_a_replaced_template_env    # a Jinja env without kweb's globals renders _header.html
def test_mounting_alone_does_not_disable_auth         # kweb2.app mounted in a bare app still refuses
```

- [ ] **Step 2:** Run `tests/test_web_auth.py` — FAIL.

- [ ] **Step 3: Implement the classes and middleware** in `web_auth.py`.
  - Order for each `http` request: public path passes; unsafe method (`POST`/`PUT`/`PATCH`/`DELETE`) without a valid bearer on an `/api/` path must have `Origin` equal (case-insensitive) to `"{scheme}://{Host}"`, else `403` JSON; a valid session passes; on `/api/` a valid bearer passes, else `401` JSON `{"error": "unauthorized"}`; otherwise `303` to `/login`. The origin check applies to public paths too, so run it before the public pass.
  - When `external_auth()` is true, every request passes straight through.
  - Scope type `lifespan` passes through. Any other non-`http` type is closed, not passed.

- [ ] **Step 4: Wire into `kweb2.py`.**
  - `app.add_middleware(AuthMiddleware)` goes **before** the `TrustedHostMiddleware` line, so the Host check stays outermost.
  - `lifespan` calls `get_state()` outside the database `try`, so an `AuthConfigError` stops startup.
  - Routes: `login_page` (GET), `login` (POST, `passphrase: str = Form("")`; failure sleeps 1s and returns the form with `401`), `logout` (POST, `303` to `/login`, deletes the cookie). `time.sleep` in a plain `def` runs in the threadpool.
  - `login.html`: standalone page with the existing stylesheet, no nav, one `type="password"` field `name="passphrase"`, autofocus, and "Incorrect passphrase" on failure.

  - With `external_auth()`: `lifespan` does not call `get_state()`, and the three routes raise `404`.
  - Register `builtin_auth` (returns `not external_auth()`) as a global on `templates.env`.
  - Tests restore the flag with `monkeypatch`.

- [ ] **Step 5: Header.** Wrap the button and script in `{% if builtin_auth is defined and builtin_auth() %}`, because a host app may replace the template environment. Add a `<form method="post" action="/logout">` button to `_header.html`, plus a small script wrapping `window.fetch`: if `response.redirected` and the final path is `/login`, call `location.assign("/login")`. This covers `d3.json` too; the templates use no jQuery AJAX.

- [ ] **Step 6:** `PYTHONPATH=$PWD/src pytest -rs`. Fix existing tests that reach routes through the app (at least `test_kweb_trusted_host.py`, `test_deps_private.py`, `test_kweb_help.py`, `test_package_check_upload.py`) by using the two fixtures. Do not weaken an assertion or bypass the middleware. Expected: no failures, skip count no higher than before.

- [ ] **Step 7:** Commit `feat(kweb): require a login, and a bearer token for the API`.

---

### Task 3: Startup from `kweb` and `run_fastapi.py`

**Files:**
- Modify: `src/kweb2.py` `main()`, `run_fastapi.py`
- Test: `tests/test_web_auth_startup.py`

**Interfaces — Consumes:** `prepare_for_server`, `HabitatConfig.auth_file`, `AuthConfigError`.

- [ ] **Step 1: Failing tests**, with `uvicorn.run` monkeypatched:

```python
def test_main_prints_the_passphrase_before_the_server_line(capsys, monkeypatch)
def test_main_hands_it_to_the_child(monkeypatch)          # HANDOVER_VAR set when uvicorn.run is called
def test_main_exits_with_one_line_on_bad_config(monkeypatch)   # SystemExit, message names the file
def test_run_fastapi_does_the_same(monkeypatch)
```

- [ ] **Step 2:** Run — FAIL.
- [ ] **Step 3:** In both entry points call `prepare_for_server(config.auth_file, os.environ)` before `uvicorn.run`; turn `AuthConfigError` into `sys.exit(f"Error: {exc}")`. In `main()` it comes before "Starting Kospex web server".
- [ ] **Step 4:** Tests PASS. Then check by hand on a free port: `PYTHONPATH=$PWD/src python src/kweb2.py --port 8037 --debug`, log in, touch `src/kweb2.py`, confirm the same passphrase still works after the reload and none is printed again.
- [ ] **Step 5:** Commit `feat(kweb): print the passphrase once and keep it across reloads`.

---

### Task 4: Live tests and the crawler log in

**Files:**
- Create: `tests/web_login.py`, `tests/test_web_login_helper.py`
- Modify: `tests/test_web_endpoints.py`, `tests/manual/web_crawl.py`

**Interfaces — Produces:**
```python
def configured_passphrase() -> str | None
def logged_in_session(base_url: str, passphrase: str | None) -> requests.Session   # raises LoginFailed
```

`configured_passphrase` reads `KOSPEX_WEB_PASSPHRASE`, then the auth file under the **real** home: `conftest._PRISTINE_ENV` points at a throwaway one, so use the `KOSPEX_HOME` captured before that, else `~/kospex`. Add that capture to `conftest.py`.

- [ ] **Step 1: Failing tests** (no server; fake the HTTP layer)

```python
def test_no_passphrase_raises
def test_rejected_passphrase_raises
def test_login_sends_origin                     # Origin == base_url
def test_later_redirect_to_login_raises         # a response ending at /login raises LoginFailed
def test_passphrase_comes_from_env_then_real_home_file
```

- [ ] **Step 2:** Run — FAIL.
- [ ] **Step 3:** Implement. The session carries a response hook that raises if a response redirects to `/login`. In `test_web_endpoints.py`, server down still skips; server up and login failing calls `pytest.fail` with how to set `KOSPEX_WEB_PASSPHRASE`. Log in once per module and replace every `requests.get` except the `/health` probe. Add one test that an anonymous request to `/summary/` is a `303`. Make `web_crawl.py` use the same helper and keep `/logout` out of its links.
- [ ] **Step 4:** Start the branch's kweb on a free port with `KOSPEX_WEB_PASSPHRASE` set, point `BASE_URL` at it, and run `test_web_endpoints.py` and `web_crawl.py --base-url ...`. All web tests run (none skipped) and pass; the crawl reports no failures. Then run once with a wrong passphrase: the web tests fail.
- [ ] **Step 5:** Commit `test(kweb): log in before testing a live server`.

---

### Task 5: Documentation

Also document `use_external_auth()` for embedding applications, naming no product, and say that auth-file values containing `${` or ` #` must be in single quotes.

**Files:**
- Create: `docs/kweb/authentication.md`
- Modify: `docs/kweb/index.md`, `docs/sitemap.xml`, `docs/configuration.md`, `docs/web-endpoint-testing.md`, `CLAUDE.md`, `CHANGELOG.md`, `changes/202612-kweb-single-user-auth.md` (status)

- [ ] **Step 1:** User page: first login, the auth file, `KOSPEX_API_TOKEN` with a `curl` example, 8-hour sessions, restart logs out, Docker (the passphrase is in the container output), several ports (Step 3), and what it does not do: plain HTTP, not for network exposure.
- [ ] **Step 2:** Add `## Unreleased` to `CHANGELOG.md`, marked **breaking**: unauthenticated requests are now refused, and `kospex.auth.env` is created on the next run.
- [ ] **Step 3:** Say that several kwebs on different ports can be logged in at once: each needs its own login, and a passphrase set in the auth file works for all.
- [ ] **Step 4:** `PYTHONPATH=$PWD/src pytest -rs` — PASS.
- [ ] **Step 5:** Commit `docs(kweb): authentication`.
