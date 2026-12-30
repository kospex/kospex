# Web UI authentication

[kweb](./) asks for a passphrase before it shows anything. There is one user and no
username. You don't need to set anything up to try it.

## First login

```
$ kweb
No passphrase configured. For this run only:
    Xk3v9QpL2mNs8TfRz1aBcd
To set your own, edit /Users/you/kospex/kospex.auth.env
Starting Kospex web server on 127.0.0.1:8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) and enter the passphrase. Without
one configured, kweb makes a new one each time it starts and prints it on the console.
kweb doesn't write it to a file or a log. If you redirect or capture the console
output, the passphrase is in what you captured.

## Setting your own passphrase

kospex creates `kospex.auth.env` in your kospex home (`~/kospex` unless you set
`KOSPEX_HOME`) with every line commented out. Uncomment and set what you need:

```bash
KOSPEX_WEB_PASSPHRASE=replace-with-a-long-passphrase
KOSPEX_API_TOKEN=replace-with-a-token-of-at-least-32-characters
```

| Setting | Minimum length | If unset |
|---|---|---|
| `KOSPEX_WEB_PASSPHRASE` | 8 characters | A new one is generated at each start |
| `KOSPEX_API_TOKEN` | 32 characters | Token access to `/api/` is off |

Restart kweb after changing either one.

- A value in the environment wins over the file. An empty value counts as unset, and
  spaces at either end are ignored. A value in [`kospex.env`](../configuration) counts
  as the environment, but keep these two in the auth file.
- Put a value in single quotes if it contains anything other than letters, digits
  and `-_.`: `KOSPEX_WEB_PASSPHRASE='my phrase #1'`. Without quotes, a space followed
  by `#` starts a comment and the rest is dropped. In double quotes, a backslash
  starts an escape such as `\n`. In single quotes, only `\\` and `\'` are escapes.
- The auth file is read as written: `${NAME}` in a value stays as those characters
  and is not replaced by an environment variable.
- Values are stored as plain text. Don't reuse a password from somewhere else.
- The file must be readable only by you. If group or others have any access, kweb
  refuses to start: run `chmod 600 ~/kospex/kospex.auth.env`. This check is skipped
  on Windows.
- A value that is too short also stops kweb from starting.
- kospex never changes the file once it exists.

## Sessions

- A login lasts 8 hours from when you log in. Using kweb doesn't extend it.
- **Log out** in the page header ends the session.
- Sessions are held in memory, so restarting kweb logs you out. That includes the
  automatic reload under `--debug` or `run_fastapi.py`. A generated passphrase stays
  the same across a reload.
- With reload on, stop and start kweb after editing `kospex.env` or `kospex.auth.env`.
  A reload keeps the environment kweb started with.

## Returning to the page you asked for

If you open a link while logged out, kweb sends you to the login page and, once you log in,
back to that page, query string included. This applies to pages only: `/api/` requests
get a `401`, and a form submitted without a session lands on the home page.

Only a path on the same kweb is accepted: it must start with a single `/`, use plain
printable characters, and not be a login page. Anything else, such as `//example.com` or
a full URL, is ignored and you land on the home page. kweb also writes a warning to its log,
`Refused login return address (possible open redirect probe)`, with the value shown
escaped and cut to 200 characters.

## Wrong passphrases

A wrong passphrase is answered after one second, and kweb checks one login at a time.
Another attempt made during that time gets `429` without being checked.

This means something that keeps sending guesses can stop you logging in while it runs.
Sessions you already have and the API token still work. Your real protection is a
generated or long passphrase.

## API access

Set `KOSPEX_API_TOKEN` to call `/api/` from a script. You can generate one with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put it in the auth file, restart kweb, then send it as a bearer token. This `curl`
example reads it from a shell variable, so set that in your shell first:

```bash
curl -H "Authorization: Bearer $KOSPEX_API_TOKEN" http://127.0.0.1:8000/api/repos/
```

The token works on `/api/` only. An API request without a valid token or session gets
`401`. Any other page without a session redirects to `/login`. `/health`, `/login` and
the files under `/static/` need no login.

### The Origin header

Every method other than `GET`, `HEAD` and `OPTIONS` must send an `Origin` header that
matches the scheme and `Host` of the request, or it gets `403`. The one exception is a
request to `/api/` with a valid bearer token. Browsers send `Origin` themselves. A
script that posts anywhere else, including to `/login`, has to add it.

## Docker

The generated passphrase is in the container's console output (`docker logs`). To keep
one passphrase, set `KOSPEX_WEB_PASSPHRASE` in the container's environment, or in
`kospex.auth.env` in its kospex home.

If the browser reaches the container by a name or address other than `localhost`, add
it to `KOSPEX_WEB_ALLOWED_HOSTS`; see [Web UI access](../configuration#web-ui-access).
That is for reaching kweb on your own machine. kweb is meant to run on localhost only,
not on a network.

## Several kwebs on different ports

You can be logged in to several at once. Each keeps its own sessions, so each needs its
own login. A passphrase set in the auth file works for all of them that share the
kospex home.

## What this does not protect against

kweb is a local tool. The login stops someone casually using it, but **it does not make
kweb safe to expose to a network or the internet**.

- kweb serves plain HTTP, so the passphrase, session cookie and API token are not
  encrypted on the way.
- Browsers send the session cookie to any other web server on the same hostname,
  whatever its port. Another local web app you open on `localhost` receives your kweb
  session cookie.
- There are no users, roles or token scopes.
- It does not protect the files: anyone who can read your kospex home can read the
  database and the auth file.

## Embedding kweb in another application

An application that mounts `kweb2.app` and authenticates in front of it can turn kweb's
own login off, so its users don't log in twice:

```python
import kweb2

kweb2.use_external_auth()
```

kweb then lets every request through its login and `Origin` checks, `/login` and
`/logout` return `404`, there is no logout button, and no passphrase is generated or
read. The `Host` header check stays on. **Your application is then responsible for
authentication and for protecting requests that change anything.**

This is only available as a function call. No setting turns authentication off, and
mounting kweb does not.
