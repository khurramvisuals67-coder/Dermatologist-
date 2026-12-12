"""Private chat sessions + abuse protection.

PRIVATE: every call that touches a chat (messages, verify, booking, history) needs BOTH the session id and the secret
token that was returned once when the session was created (header X-Session-Token). Only a SHA-256 hash of the token is
stored, so a database leak does not expose live sessions. A wrong id, wrong token, unknown or expired session all give the
same 404, so ids cannot be probed.
PUBLIC: /api/public/* serves clinic-wide information only (menu, prices, free times, address). It never returns patient data.
"""
import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from .config import get_settings
from .db import fetch_one


def new_token() -> tuple[str, str]:
    t = secrets.token_urlsafe(32)
    return t, hash_token(t)


def hash_token(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


NOT_FOUND = HTTPException(404, "Chat session not found. Please start a new chat.")


def load_session(c, session_id, token: str | None) -> dict:
    """Return the session row if (and only if) the token matches and the session has not expired. Touches last_active_at."""
    ttl = get_settings().session_ttl_hours
    row = fetch_one(c, """select id, token_hash, language, verified_patient_id, last_active_at,
                                 (now() - last_active_at) < make_interval(hours => %s) as fresh
                          from chat_sessions where id=%s""", (ttl, session_id))
    if not row or not row["token_hash"] or not token or not hmac.compare_digest(row["token_hash"], hash_token(token)):
        raise NOT_FOUND
    if not row["fresh"]:
        raise NOT_FOUND
    c.execute("update chat_sessions set last_active_at=now() where id=%s", (session_id,))
    return row


# ---------------------------------------------------------------- rate limiting (in-process sliding window)
_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(key: str, limit: int, window_seconds: int) -> None:
    """Raise 429 when `key` has been used more than `limit` times in the last `window_seconds`."""
    now = time.monotonic()
    with _lock:
        q = _hits[key]
        while q and now - q[0] > window_seconds:
            q.popleft()
        if len(q) >= limit:
            retry = max(1, int(window_seconds - (now - q[0])))
            raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(retry)})
        q.append(now)
        if len(_hits) > 20000:                       # keep memory bounded
            for k in [k for k, v in _hits.items() if not v][:5000]:
                _hits.pop(k, None)


def reset_rate_limits() -> None:           # used by tests
    with _lock:
        _hits.clear()
