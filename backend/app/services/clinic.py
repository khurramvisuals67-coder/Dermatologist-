"""Small helpers: clinic settings and phone normalisation."""
import re
from typing import Any

from ..db import cached_all, fetch_all

LIVE_STATUSES = ("requested", "pending_approval", "confirmed", "rescheduled")


def get_settings_map(c) -> dict[str, dict]:
    rows = fetch_all(c, "select key, value, is_confirmed, note from clinic_settings")
    return {r["key"]: r for r in rows}


def _settings(c) -> dict[str, dict]:
    return {r["key"]: r for r in cached_all(c, "select key, value, is_confirmed from clinic_settings")}


def setting(c, key: str, default: Any = None) -> Any:
    r = _settings(c).get(key)
    if r is None or r["value"] is None:
        return default
    return r["value"]


def confirmed_setting(c, key: str) -> Any:
    """Return a setting only if the clinic has confirmed it (is_confirmed = true), else None."""
    r = _settings(c).get(key)
    if r and r["is_confirmed"] and r["value"] is not None:
        return r["value"]
    return None


def normalize_phone(raw: str | None) -> str | None:
    """Return a Pakistani mobile in 03xxxxxxxxx form, or None if it does not look like one."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("0092"):
        digits = digits[4:]
        digits = "0" + digits
    elif digits.startswith("92") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif len(digits) == 10 and digits.startswith("3"):
        digits = "0" + digits
    if len(digits) == 11 and digits.startswith("03"):
        return digits
    return None


PHONE_RE = re.compile(r"(?:\+?92|0)?[\s-]?3\d{2}[\s-]?\d{7}")


def extract_phone(text: str) -> str | None:
    for m in PHONE_RE.finditer(text):
        p = normalize_phone(m.group(0))
        if p:
            return p
    return None
