"""Available-slot calculation. Slots are derived from doctor schedules, breaks, exceptions
(leave / holiday / blocked / extra hours) and existing live appointments. Nothing is a fixed list."""
from datetime import date, datetime, time, timedelta

from ..db import fetch_all, fetch_one, now_local
from .clinic import LIVE_STATUSES, setting


def _mins(t: time) -> int:
    return t.hour * 60 + t.minute


def _t(m: int) -> time:
    return time(m // 60, m % 60)


def fmt(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _overlap(a0: int, a1: int, b0: int, b1: int) -> bool:
    return a0 < b1 and b0 < a1


def _day_grid(doctor_id, day: date, sched: dict | None, exc: list[dict], booked: list[tuple[int, int]],
              duration_minutes: int | None, now: datetime, notice: int, default_dur: int) -> list[dict]:
    """Every bookable start time of one day with a status: 'free', 'booked' (overlaps a live appointment) or
    'past' (too soon / already gone). Pure function: callers load the rows (one day, or a whole month in bulk)."""
    if day < now.date():
        return []
    if any(e["exception_type"] in ("leave", "holiday", "blocked") and e["start_time"] is None for e in exc):
        return []                                    # whole-day closure

    step = sched["slot_duration_minutes"] if sched else default_dur
    dur = duration_minutes or step

    windows: list[tuple[int, int]] = []
    if sched:
        s0, s1 = _mins(sched["start_time"]), _mins(sched["end_time"])
        if sched["break_start"] is not None:
            b0, b1 = _mins(sched["break_start"]), _mins(sched["break_end"])
            windows += [(s0, min(b0, s1)), (max(b1, s0), s1)]
        else:
            windows.append((s0, s1))
    for e in exc:
        if e["exception_type"] == "extra_hours":
            windows.append((_mins(e["start_time"]), _mins(e["end_time"])))

    blocked = [(_mins(e["start_time"]), _mins(e["end_time"])) for e in exc
               if e["exception_type"] in ("leave", "holiday", "blocked") and e["start_time"] is not None]
    earliest = now.hour * 60 + now.minute + notice if day == now.date() else None

    seen, out = set(), []
    for w0, w1 in windows:
        t = w0
        while t + dur <= w1:
            if t not in seen and not any(_overlap(t, t + dur, b0, b1) for b0, b1 in blocked):
                if earliest is not None and t < earliest:
                    status = "past"
                elif any(_overlap(t, t + dur, b0, b1) for b0, b1 in booked):
                    status = "booked"
                else:
                    status = "free"
                out.append({"doctor_id": str(doctor_id), "date": day.isoformat(), "start": fmt(t), "end": fmt(t + dur), "status": status})
            seen.add(t)
            t += step
    out.sort(key=lambda s: s["start"])
    return out


def _settings_for_slots(c) -> tuple[int, int]:
    return (int(setting(c, "booking_notice_minutes", 60) or 0), int(setting(c, "default_appointment_duration_minutes", 30) or 30))


def get_day_slots(c, doctor_id, day: date, duration_minutes: int | None = None,
                  now: datetime | None = None, ignore_appointment_id=None) -> list[dict]:
    """All start times of the day with status free / booked / past (booked ones are shown red in the calendar)."""
    now = now or now_local()
    if day < now.date():
        return []
    sched = fetch_one(c, "select * from doctor_schedules where doctor_id=%s and weekday=%s and is_active", (doctor_id, day.weekday()))
    exc = fetch_all(c, "select * from schedule_exceptions where doctor_id=%s and exception_date=%s", (doctor_id, day))
    params = [doctor_id, day, list(LIVE_STATUSES)]
    sql = "select id, start_time, end_time from appointments where doctor_id=%s and appointment_date=%s and status = any(%s)"
    if ignore_appointment_id:
        sql += " and id <> %s"
        params.append(ignore_appointment_id)
    booked = [(_mins(a["start_time"]), _mins(a["end_time"])) for a in fetch_all(c, sql, params)]
    notice, default_dur = _settings_for_slots(c)
    return _day_grid(doctor_id, day, sched, exc, booked, duration_minutes, now, notice, default_dur)


def get_available_slots(c, doctor_id, day: date, duration_minutes: int | None = None,
                        now: datetime | None = None, ignore_appointment_id=None) -> list[dict]:
    """Return [{'doctor_id','date','start':'HH:MM','end':'HH:MM'}] that are genuinely free."""
    return [{k: s[k] for k in ("doctor_id", "date", "start", "end")}
            for s in get_day_slots(c, doctor_id, day, duration_minutes, now, ignore_appointment_id) if s["status"] == "free"]


def calendar_status(c, doctor_ids, start: date, end: date, duration_minutes: int | None = None) -> dict[str, str]:
    """{iso_date: 'open' | 'full'} for every working day in [start, end], computed with 3 bulk queries.
    'full' = the clinic works that day but every remaining time is already booked."""
    if not doctor_ids:
        return {}
    ids = list(doctor_ids)
    now = now_local()
    sched = {(r["doctor_id"], r["weekday"]): r for r in
             fetch_all(c, "select * from doctor_schedules where doctor_id = any(%s) and is_active", (ids,))}
    exc: dict = {}
    for r in fetch_all(c, "select * from schedule_exceptions where doctor_id = any(%s) and exception_date between %s and %s", (ids, start, end)):
        exc.setdefault((r["doctor_id"], r["exception_date"]), []).append(r)
    booked: dict = {}
    for r in fetch_all(c, """select doctor_id, appointment_date, start_time, end_time from appointments
                             where doctor_id = any(%s) and appointment_date between %s and %s and status = any(%s)""",
                       (ids, start, end, list(LIVE_STATUSES))):
        booked.setdefault((r["doctor_id"], r["appointment_date"]), []).append((_mins(r["start_time"]), _mins(r["end_time"])))
    notice, default_dur = _settings_for_slots(c)
    out: dict[str, str] = {}
    d = start
    while d <= end:
        any_slot = any_free = False
        for doc in ids:
            s = sched.get((doc, d.weekday()))
            e = exc.get((doc, d), [])
            if not s and not any(x["exception_type"] == "extra_hours" for x in e):
                continue
            grid = _day_grid(doc, d, s, e, booked.get((doc, d), []), duration_minutes, now, notice, default_dur)
            any_slot = any_slot or any(g["status"] != "past" for g in grid)
            any_free = any_free or any(g["status"] == "free" for g in grid)
        if any_free:
            out[d.isoformat()] = "open"
        elif any_slot:
            out[d.isoformat()] = "full"
        d += timedelta(days=1)
    return out


def find_next_days_with_slots(c, doctor_id, from_day: date, max_days: int = 14, limit: int = 3,
                              duration_minutes: int | None = None) -> list[date]:
    days = []
    d = from_day
    for _ in range(max_days):
        if get_available_slots(c, doctor_id, d, duration_minutes):
            days.append(d)
            if len(days) >= limit:
                break
        d += timedelta(days=1)
    return days


def open_dates(c, doctor_ids, start: date, end: date) -> list[date]:
    """Days in [start, end] on which at least one doctor works (weekly schedule, minus whole-day leave/holiday).
    Two cheap queries; does NOT look at bookings, so a listed day can still turn out to be full."""
    if not doctor_ids:
        return []
    sched = fetch_all(c, "select doctor_id, weekday from doctor_schedules where doctor_id = any(%s) and is_active", (list(doctor_ids),))
    exc = fetch_all(c, """select doctor_id, exception_date, exception_type, start_time from schedule_exceptions
                          where doctor_id = any(%s) and exception_date between %s and %s""", (list(doctor_ids), start, end))
    weekly = {(r["doctor_id"], r["weekday"]) for r in sched}
    off = {(r["doctor_id"], r["exception_date"]) for r in exc if r["start_time"] is None and r["exception_type"] in ("leave", "holiday", "blocked")}
    extra = {(r["doctor_id"], r["exception_date"]) for r in exc if r["exception_type"] == "extra_hours"}
    out, d = [], start
    while d <= end:
        for doc in doctor_ids:
            if (doc, d) in extra or ((doc, d.weekday()) in weekly and (doc, d) not in off):
                out.append(d)
                break
        d += timedelta(days=1)
    return out
