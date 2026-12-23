"""Check a LINE Login ID token with LINE's own verify endpoint.

https://developers.line.biz/en/reference/line-login/#verify-id-token
LINE checks the signature, expiry and that the token was issued for our channel.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

VERIFY_URL = "https://api.line.me/oauth2/v2.1/verify"
ISSUER = "https://access.line.me"


class LineRejected(Exception):
    """LINE says the token is not valid."""


class LineUnavailable(Exception):
    """LINE could not be reached, so nothing is known about the token."""


def verify_id_token(id_token: str, channel_id: str, timeout: float = 10.0) -> tuple[str, str]:
    """(LINE user id for our channel, display name). Blocking: call it in a thread."""
    body = urllib.parse.urlencode({"id_token": id_token, "client_id": channel_id}).encode()
    try:
        with urllib.request.urlopen(VERIFY_URL, data=body, timeout=timeout) as r:
            claims = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 400:
            raise LineRejected("LINE ไม่รับ ID token นี้") from e
        raise LineUnavailable(f"LINE ตอบ {e.code}") from e
    except (OSError, ValueError) as e:
        raise LineUnavailable("ติดต่อ LINE ไม่ได้") from e
    if claims.get("iss") != ISSUER or claims.get("aud") != channel_id or not claims.get("sub"):
        raise LineRejected("ID token ไม่ใช่ของ channel นี้")
    return claims["sub"], claims.get("name") or "ไม่มีชื่อ"
