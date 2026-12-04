"""Drive an ASGI app with one raw HTTP request.

starlette's TestClient needs httpx2, which is not installed here, so suites
using it skip. A raw call runs everywhere and goes through every middleware.
"""
import asyncio

from starlette.datastructures import Headers

DEFAULT_HOST = "localhost:8000"


def call(app, method, path, headers: dict | None = None, body: bytes = b""):
    """Send one request to `app` and return (status, Headers, body bytes).

    `Host: localhost:8000` is sent unless `headers` names a host. Header values
    may be str (encoded as latin-1, as on the wire) or bytes. `path` may carry
    a query string.
    """
    raw_headers = {"host": DEFAULT_HOST}
    for name, value in (headers or {}).items():
        raw_headers[name.lower()] = value
    if body and "content-length" not in raw_headers:
        raw_headers["content-length"] = str(len(body))
    encoded = [
        (name.encode("latin-1"),
         value if isinstance(value, bytes) else value.encode("latin-1"))
        for name, value in raw_headers.items()
    ]
    route, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": route,
        "raw_path": route.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": encoded,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }
    sent = []
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        # The client stays connected: a streaming response listens for a
        # disconnect while it sends, and an immediate one would cut it short.
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    content = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], Headers(raw=start["headers"]), content
