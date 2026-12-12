"""Tiny date/time understanding for the booking chat (English + common Roman Urdu / Urdu words).
Deterministic on purpose: the LLM never decides a date."""
import difflib
import re
from datetime import date, time, timedelta

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
WEEKDAYS = {
    "monday": 0, "somwar": 0, "peer": 0, "tuesday": 1, "mangal": 1, "mangalwar": 1, "wednesday": 2, "budh": 2,
    "budhwar": 2, "thursday": 3, "jumerat": 3, "friday": 4, "jumma": 4, "jumah": 4, "saturday": 5, "sunday": 6,
    "itwar": 6, "itwaar": 6,
}
TODAY_WORDS = ("today", "aaj", "آج")
TOMORROW_WORDS = ("tomorrow", "tmrw", "tommorow", "kal", "کل")
DAY_AFTER = ("day after tomorrow", "parson", "parso", "پرسوں")


def parse_date(text: str, today: date) -> date | None:
    t = text.lower()
    m = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b", t)
    if m and not re.search(r"\d{1,2}:\d{2}", m[0]):
        d, mo = int(m[1]), int(m[2])
        y = int(m[3]) if m[3] else today.year
        if y < 100:
            y += 2000
        try:
            r = date(y, mo, d)
            if not m[3] and r < today and (today - r).days > 60:
                r = date(y + 1, mo, d)      # clearly meant next year; a recent past date stays past
            return r
        except ValueError:
            return None
    names = "|".join(sorted(MONTHS, key=len, reverse=True))
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({names})\b", t) or None
    mo_first = re.search(rf"\b({names})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t)
    try:
        if m:
            d, mo = int(m[1]), MONTHS[m[2]]
        elif mo_first:
            d, mo = int(mo_first[2]), MONTHS[mo_first[1]]
        else:
            d = mo = None
        if d:
            r = date(today.year, mo, d)
            if r < today and (today - r).days > 60:
                r = date(today.year + 1, mo, d)  # e.g. "5 January" said in November
            return r         # a recent past date stays in the past so the bot can say "that date has passed"
    except ValueError:
        return None
    if any(w in t for w in DAY_AFTER):
        return today + timedelta(days=2)
    if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t) for w in TOMORROW_WORDS):
        return today + timedelta(days=1)
    if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t) for w in TODAY_WORDS):
        return today
    for w, idx in WEEKDAYS.items():
        if re.search(rf"\b{w}\b", t):
            delta = (idx - today.weekday()) % 7 or 7
            return today + timedelta(days=delta)
    # typos: "tomarrow", "tomorow", "todya", "firday" ...
    for tok in re.findall(r"[a-z]{5,}", t):
        if difflib.get_close_matches(tok, ["tomorrow"], n=1, cutoff=0.78):
            return today + timedelta(days=1)
        if difflib.get_close_matches(tok, ["today"], n=1, cutoff=0.8):
            return today
        hit = difflib.get_close_matches(tok, [w for w in WEEKDAYS if len(w) >= 6], n=1, cutoff=0.8)
        if hit:
            return today + timedelta(days=(WEEKDAYS[hit[0]] - today.weekday()) % 7 or 7)
    return None


def parse_time_pref(text: str):
    """Returns ('exact', 'HH:MM') | ('range', 'morning'|'afternoon'|'evening') | None."""
    t = text.lower()
    m = re.search(r"\b(\d{1,2})[:.](\d{2})\s*(am|pm)?\b", t)
    if m:
        h, mi, ap = int(m[1]), int(m[2]), m[3]
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if 0 <= h < 24 and 0 <= mi < 60:
            return ("exact", f"{h:02d}:{mi:02d}")
    m = re.search(r"\b(\d{1,2})\s*(am|pm)\b", t)
    if m:
        h = int(m[1])
        if m[2] == "pm" and h < 12:
            h += 12
        if m[2] == "am" and h == 12:
            h = 0
        if 0 <= h < 24:
            return ("exact", f"{h:02d}:00")
    m = re.search(r"\b(\d{1,2})\s*baje\b", t)
    if m:
        h = int(m[1])
        if 1 <= h <= 7:
            h += 12
        if 0 <= h < 24:
            return ("exact", f"{h:02d}:00")
    if re.search(r"morning|subah|صبح", t):
        return ("range", "morning")
    if re.search(r"afternoon|dopahar|dopehar|دوپہر", t):
        return ("range", "afternoon")
    if re.search(r"evening|sham|shaam|شام", t):
        return ("range", "evening")
    return None


def matches_pref(start_hhmm: str, pref) -> bool:
    if not pref:
        return True
    kind, val = pref
    h = int(start_hhmm[:2])
    if kind == "exact":
        return start_hhmm == val
    if val == "morning":
        return h < 12
    if val == "afternoon":
        return 12 <= h < 17
    return h >= 17


def to_time(hhmm: str) -> time:
    return time(int(hhmm[:2]), int(hhmm[3:5]))
