from datetime import date


def fmt_date(d: date) -> str:
    return f"{d:%a %d %b %Y}"


def fmt_time(hhmm: str) -> str:
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def ref(appt_id) -> str:
    return str(appt_id)[:8].upper()
