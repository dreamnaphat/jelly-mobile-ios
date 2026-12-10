"""Shared-secret gate — copied from Jelly (src/jelly/console/auth.py), not imported.

Used by the Phase 0 network benchmark. Phase 1 replaces it with LINE Login +
per-user tokens, but the raw-ASGI shape stays: it is the only shape that also
gates WebSocket scopes.

Jelly's original notes follow.

The console was built for `127.0.0.1`, where "whoever can open it is whoever is
sitting at the Mac" is the whole access model. Exposing it through a Cloudflare
tunnel breaks that assumption completely: the page streams every transcribed
sentence in the room — sermons, prayers, pastoral conversations — and lets the
viewer repoint the Mac's microphone and speakers and cancel an utterance
mid-service. A public URL with no gate hands all of that to anyone who finds it.

So: pass a token and every request needs it; pass nothing and the console behaves
exactly as before (local use stays frictionless, and no existing caller changes).

Written as raw ASGI rather than `@app.middleware("http")` on purpose — that
decorator never sees `websocket` scopes, and `/ws` is precisely the endpoint that
streams the room's speech. A gate that misses it would protect nothing that
matters.
"""
from __future__ import annotations

import hmac
import secrets
from urllib.parse import parse_qs

COOKIE = "jm_auth"
#  ?k=<token> once per device; the cookie carries it afterwards so a phone kept
#  on the page across a service does not need the token in every URL.
QUERY_KEY = "k"

_DENIED_HTML = (
    "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
    "<title>ต้องใช้รหัส</title>"
    "<style>body{font:16px/1.6 -apple-system,sans-serif;max-width:30em;"
    "margin:18vh auto;padding:0 1.2em;color:#1a1d23}"
    "code{background:#eee;padding:2px 6px;border-radius:4px}</style>"
    "<h1>ต้องใช้รหัส</h1><p>เปิดด้วย <code>?k=รหัส</code> ต่อท้าย URL ครั้งเดียว</p>"
).encode()


def new_token() -> str:
    """A token short enough to type on a phone, long enough not to be guessed."""
    return secrets.token_urlsafe(18)


class TokenGate:
    """ASGI middleware: allow the request only if it carries the token."""

    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    def _authorized(self, scope) -> tuple[bool, bool]:
        """(allowed, should_set_cookie) — the cookie is set only when the token
        arrived in the query string, i.e. on this device's first visit."""
        headers = dict(scope.get("headers") or [])
        cookie = headers.get(b"cookie", b"").decode("latin-1")
        for part in cookie.split(";"):
            name, _, value = part.strip().partition("=")
            # compare_digest, not ==, so a wrong token cannot be found a
            # character at a time by timing the response.
            if name == COOKIE and hmac.compare_digest(value, self.token):
                return True, False
        qs = parse_qs((scope.get("query_string") or b"").decode("latin-1"))
        for value in qs.get(QUERY_KEY, []):
            if hmac.compare_digest(value, self.token):
                return True, True
        bearer = headers.get(b"authorization", b"").decode("latin-1")
        if bearer.startswith("Bearer ") and hmac.compare_digest(bearer[7:], self.token):
            return True, False
        return False, False

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        allowed, set_cookie = self._authorized(scope)
        if not allowed:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/html; charset=utf-8")]})
                await send({"type": "http.response.body", "body": _DENIED_HTML})
            return
        if not set_cookie:
            await self.app(scope, receive, send)
            return

        async def _send(message):
            if message["type"] == "http.response.start":
                message = dict(message)
                # Session cookie (no Max-Age): closing the browser drops it.
                # SameSite=Lax so a link from elsewhere still works; Secure is
                # omitted because the tunnel terminates TLS and plain-http LAN
                # use must keep working.
                message["headers"] = list(message.get("headers") or []) + [
                    (b"set-cookie",
                     f"{COOKIE}={self.token}; Path=/; HttpOnly; SameSite=Lax".encode()),
                ]
            await send(message)

        await self.app(scope, receive, _send)
