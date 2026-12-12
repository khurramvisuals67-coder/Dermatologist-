"""Staff authentication for the LOCAL prototype: one env-configured login that issues a short-lived JWT.
Production should replace this with Supabase Auth (or similar) and per-user roles."""
import hmac
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Header, HTTPException

from .config import get_settings


def check_login(username: str, password: str) -> bool:
    s = get_settings()
    return hmac.compare_digest(username.encode(), s.staff_username.encode()) and \
        hmac.compare_digest(password.encode(), s.staff_password.encode())


def create_token(username: str) -> str:
    s = get_settings()
    exp = datetime.now(timezone.utc) + timedelta(hours=s.jwt_hours)
    return jwt.encode({"sub": username, "role": "doctor_admin", "exp": exp}, s.jwt_secret, algorithm="HS256")


def require_staff(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Staff login required")
    try:
        data = jwt.decode(authorization[7:], get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired or invalid. Please sign in again.")
    return data["sub"]
