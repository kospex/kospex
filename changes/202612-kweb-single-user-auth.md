# kweb single-user authentication

**Status:** built. User docs: `docs/kweb/authentication.md`.

## Intent

kweb has no login. It runs locally, but someone seeing it for the first time does not know
that, and an unauthenticated web app looks careless. Later features will write to the
database and start actions, and those need basic access control in front of them first.

## Goals

- Login is on by default, with no setup needed to try it.
- One user: a passphrase, no username.
- Programmatic access to `/api/` with a token.
- New routes are protected without anyone remembering to do it.
- A sound base for future write actions.

## Non-goals

- Users, roles, usernames, OAuth, token scopes.
- Making kweb safe to expose on a network. It stays a local tool. This is plain HTTP.
- Moving other tokens (GitHub, Snyk, Bitbucket) out of their current places.
- The write actions themselves, such as running `krunner` through `kospex-agent`. Those get
  their own design.
- Data stored against a session. Add it when a feature needs it.

## Anti-goals

- A login that can be passed by a route nobody listed.
- A generated secret written to disk or to a log file.

## Approaches

| Approach | Trade-off |
|---|---|
| **Login page and session cookie (chosen)** | Most code. Gives a visible login screen and a real logout |
| HTTP Basic | Very little code. Browser popup, unreliable logout, credentials sent automatically |
| Startup link with `?token=` | Little code. No visible login screen, token lands in history and logs |

For the cookie, a random token held in server memory was chosen over Starlette's
`SessionMiddleware` (needs `itsdangerous`, last released April 2024), signing with `hmac`
(our own signing and expiry code), and JWT or OAuth libraries (built for user accounts).
**No new dependency.** `python-multipart`, needed for the login form, is already one.

## Configuration

| Setting | Purpose | If unset |
|---|---|---|
| `KOSPEX_WEB_PASSPHRASE` | Browser login | A new one each start: `secrets.token_urlsafe(16)` |
| `KOSPEX_API_TOKEN` | Bearer access to `/api/` | Bearer access is off. None is generated |

Each is read from the environment, then from `$KOSPEX_HOME/kospex.auth.env`.

- The auth file uses the same format and parser as `kospex.env` (`read_env_file`), but
  with `${VAR}` substitution off (`interpolate=False`), so a secret is read exactly as
  written. `kospex.env` keeps substitution. The docs advise single quotes: unquoted, a
  space followed by `#` starts a comment, and double quotes treat backslashes as escapes.
- Its values are **never** put into `os.environ`.
- kospex creates it with a commented example (below) and never writes to it again.
- If it exists and group or others have any access, kweb refuses to start and says to run
  `chmod 600`. `600` and `400` are both fine. The check is skipped on Windows.
- An empty value counts as unset.
- A configured passphrase under 8 characters, or API token under 32, stops startup with
  an error. *(my call)*

### Creating the file

`KospexUtils.init()` creates it when it is missing, in the same runs that create
directories. This covers existing installs as well as a fresh `KOSPEX_HOME`, unlike the
default `kospex.env`, which is only written for a new home. *(my call)*

- Created with mode `600` from the start (`os.open` with `O_CREAT | O_EXCL`), not created
  and then changed.
- An existing file is never overwritten or re-permissioned.
- Every line is a comment, so a new file changes nothing: kweb still generates a
  passphrase.
- If it cannot be created, warn and carry on.

```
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
```

`kospex.env` is already loaded into the environment, so a value there would be honoured as
an environment variable. The docs point users to the auth file instead.

## Startup

```
$ kweb
No passphrase configured. For this run only:
    Xk3v9QpL2mNs8TfRz1aBcd
To set your own, edit /Users/you/kospex/kospex.auth.env
Starting Kospex web server on 127.0.0.1:8000
```

- A generated passphrase goes to the console with `print`, never through the logger.
- A configured passphrase or token is never printed.
- A generated passphrase is followed by the full path of the auth file, so an existing
  user learns the file is there.
- **`--debug` / reload:** the passphrase is generated once in the parent process and handed
  to the reload child, so code edits do not change it. This applies to `kweb` and
  `run_fastapi.py`. The hand-over uses a private environment variable which the child reads
  and then removes from its own environment. A handed-over value shorter than 8 characters
  is ignored, and the child generates and prints its own.
- Removing the variable changes only the child's `os.environ`. The child's initial process
  environment, as the OS recorded it at exec, still holds the generated passphrase, so the
  same user (or root) can read it, for example with `ps eww` or `/proc/<pid>/environ`.
  Other users cannot. Setting `KOSPEX_WEB_PASSPHRASE` avoids the hand-over entirely.
- Started any other way (`uvicorn kweb2:app`), the app generates and prints one at startup.
  It is never left without a passphrase.
- No environment variable or file setting turns authentication off. *(my call)* Only code
  can, for an embedding application (below).

## Sessions

- At login: `secrets.token_urlsafe(32)`, kept in an in-memory dict with its expiry.
- Cookie `kospex_session_<port>`, such as `kospex_session_8000`: `HttpOnly`,
  `SameSite=Strict`, `Path=/`. Not `Secure`, because kweb is served over HTTP.
- The port is in the name because browsers share cookies across ports, so with one name,
  logging in to a second kweb would log you out of the first. It is taken from the
  request's `Host` header, so it holds however kweb was started. With no port there, or
  one that is not all digits, the scheme's default is used (80 or 443).
- Each kweb keeps its own sessions, so each needs its own login. A passphrase set in the
  auth file works for all of them.
- Expires 8 hours after login, not extended by use. *(my call)*
- Logout removes the token server-side and clears the cookie.
- Restarting kweb, including a debug reload, ends all sessions.
- Expired entries are removed as new ones are added.
- This assumes the single uvicorn process kweb runs today.

## Login and logout

- `GET /login`: one passphrase field, styled like the rest of kweb.
- The passphrase is stored as **plain text**, in the environment or the auth file, and
  held in memory. No hash or HMAC is stored. The API token is the same.
- `POST /login`: compare with `hmac.compare_digest`, which despite its name computes no
  digest: it is a constant-time equality check. Pass it UTF-8 bytes, because with `str`
  arguments it raises `TypeError` on non-ASCII text. Success redirects to `/`. Failure
  shows the form again with `401` after a one second delay that does not block other
  requests.
- Only one login is checked at a time, across the process: an attempt made while another is
  being checked or delayed gets `429` with the form, without its passphrase being checked,
  and never waits, so parallel requests cannot multiply the guess rate.
- Success always goes to `/`. There is no "return to" parameter, which avoids an open
  redirect. *(my call)*
- `POST /logout`, from a button in the shared header, shown on every page that has it.

## Enforcement

One middleware in front of everything, denying by default.

| Request | Accepted | If it fails |
|---|---|---|
| `/login`, `/health`, `/static/…` | No auth | |
| `/api/…` | Session cookie, or bearer token | `401` JSON, never a redirect |
| Everything else, including `/docs` and `/openapi.json` | Session cookie | `303` to `/login` |

- Bearer form: `Authorization: Bearer <token>`, compared with `hmac.compare_digest`. It
  works on `/api/` only.
- `/health` stays public because the web tests and crawler poll it and it returns only a
  fixed status. `/api/health` is protected like the rest of `/api/`. *(my call)*
- The existing Host header check must still run first, so it has to be the outer
  middleware.

### Write protection

For every method except `GET`, `HEAD` and `OPTIONS` (so `POST`, `PUT`, `PATCH`, `DELETE`
and any other), a request that does not carry a valid bearer token to `/api/` must send an
`Origin` header that matches the request's own scheme and `Host`. Otherwise `403`. This
includes `/login` and `/logout`.

`SameSite=Strict` alone is not enough: other apps on other `localhost` ports count as the
same site.

Rule for future work: anything that changes data or starts an action is never a `GET`.

## Embedding applications

An application can mount `kweb2.app` inside its own and authenticate in front of it. A
mounted app still runs its own middleware, so without an opt-out its users would have to
log in twice.

`kweb2.use_external_auth()` hands access control to the host application:

- kweb's authentication and `Origin` checks pass every request through.
- `/login` and `/logout` return `404`, and the header shows no logout button.
- No passphrase is generated and the auth file is not read.
- The Host header check stays on.
- It is a function call only. kweb never decides this by detecting that it is mounted,
  which would silently leave anyone who mounts it unprotected.

The host application is then responsible for authentication and for protecting writes.

## Testing

Unit tests:
- External auth: routes open, `/login` and `/logout` `404`, nothing read or generated,
  Host check still on.
- Walk `app.routes` and assert that every route except the public list refuses a request
  with no credentials.
- Login success and failure, logout, expiry, a made-up cookie.
- Bearer: right, wrong, unconfigured, and refused outside `/api/`.
- `Origin`: missing, wrong port, `null`, correct.
- Auth file: created once with mode `600`, never overwritten, all comments, precedence, permissions, short values, values not in `os.environ`.

Existing tests and tools that call kweb must log in:
- `tests/test_web_endpoints.py` and `tests/manual/web_crawl.py` read
  `KOSPEX_WEB_PASSPHRASE`, falling back to the auth file, and log in once. If a server is
  up but they cannot log in, the tests **fail** rather than skip.
- Tests that use `TestClient` need a logged-in client.

## Documentation

- A user section in the docs site: passphrase, auth file, API token, what this does and
  does not protect against.
- `docs/configuration.md` and `CLAUDE.md`: the two settings and the auth file.
- CHANGELOG under `## Unreleased`. This is a **breaking change**: scripts that call kweb
  without credentials will stop working.

## Left to the builder

Module layout, the login page's markup, and how the front-end handles a session that
expires while a page is making background requests (it should end up at the login page,
not show a broken chart).
