"""Conflict-safe booking. Three layers stop double booking:
  1. a per-doctor/day advisory lock serialises concurrent bookings,
  2. the slot is re-checked against live appointments inside the transaction,
  3. the database exclusion constraint `appointments_no_overlap` rejects any overlap that slips through.
"""
from datetime import date, time

import psycopg.errors

from ..db import fetch_one
from .clinic import LIVE_STATUSES, setting
from .notifications import create_notification
from .patient_messages import post_update
from .slots import _mins, fmt, get_available_slots


class BookingError(Exception):
    """Base class (message is safe to show staff)."""


class SlotUnavailable(BookingError):
    pass


class NotFound(BookingError):
    pass


VALID_STATUSES = ("requested", "pending_approval", "confirmed", "rescheduled", "cancelled", "completed", "no_show")


def _lock(c, doctor_id, day: date):
    c.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"appt:{doctor_id}:{day.isoformat()}",))


def _parse_time(v) -> time:
    if isinstance(v, time):
        return v
    h, m = str(v).split(":")[:2]
    return time(int(h), int(m))


def create_appointment(c, *, patient_id, doctor_id, day: date, start, end=None, treatment_id=None,
                       concern: str | None = None, note: str | None = None, source: str = "local_chatbot",
                       session_id=None, status: str | None = None, enforce_schedule: bool = True) -> dict:
    start_t = _parse_time(start)
    duration = None
    if end is not None:
        duration = _mins(_parse_time(end)) - _mins(start_t)
    elif treatment_id:
        r = fetch_one(c, "select default_duration_minutes from treatments where id=%s", (treatment_id,))
        duration = r["default_duration_minutes"] if r else None
    _lock(c, doctor_id, day)

    slots = get_available_slots(c, doctor_id, day, duration)
    match = next((s for s in slots if s["start"] == fmt(_mins(start_t))), None)
    if enforce_schedule:
        if match is None:
            raise SlotUnavailable("That time is no longer available.")
        end_t = _parse_time(match["end"])
    else:
        # staff override: any time that does not overlap another live appointment
        step = duration or int(setting(c, "default_appointment_duration_minutes", 30) or 30)
        end_t = _parse_time(end) if end is not None else _parse_time(fmt(_mins(start_t) + step))

    mode = setting(c, "confirmation_mode", "auto_confirm")      # clinic decision: bookings are confirmed instantly
    if status is None:
        status = "confirmed" if mode == "auto_confirm" else "pending_approval"
    if status not in VALID_STATUSES:
        raise BookingError("Invalid status.")

    try:
        with c.transaction():  # savepoint, so an overlap does not poison the outer transaction
            row = c.execute(
                """insert into appointments
                     (patient_id, doctor_id, treatment_id, appointment_date, start_time, end_time, status,
                      patient_concern, patient_note, booking_source, chat_session_id)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
                (patient_id, doctor_id, treatment_id, day, start_t, end_t, status, concern, note, source, session_id),
            ).fetchone()
    except psycopg.errors.ExclusionViolation:
        raise SlotUnavailable("That time was just taken.")

    p = fetch_one(c, "select full_name from patients where id=%s", (patient_id,))
    when = f"{day.isoformat()} {fmt(_mins(start_t))}"
    if status == "confirmed":
        create_notification(c, ntype="appointment_confirmed", title="Appointment confirmed",
                            message=f"{p['full_name']} is booked for {when}.", patient_id=patient_id,
                            appointment_id=row["id"], dedupe_key=f"appt_confirmed:{row['id']}")
    else:
        create_notification(c, ntype="new_appointment_request", title="New appointment request",
                            message=f"{p['full_name']} requested {when}. Concern: {concern or 'not given'}.",
                            patient_id=patient_id, appointment_id=row["id"], dedupe_key=f"appt_new:{row['id']}")
    return row


def reschedule_appointment(c, appt_id, *, day: date, start, enforce_schedule: bool = False) -> dict:
    a = fetch_one(c, "select * from appointments where id=%s for update", (appt_id,))
    if not a:
        raise NotFound("Appointment not found.")
    if a["status"] in ("cancelled", "completed", "no_show"):
        raise BookingError(f"A {a['status']} appointment cannot be rescheduled.")
    start_t = _parse_time(start)
    dur = _mins(a["end_time"]) - _mins(a["start_time"])
    _lock(c, a["doctor_id"], day)
    if enforce_schedule:
        slots = get_available_slots(c, a["doctor_id"], day, dur, ignore_appointment_id=appt_id)
        if not any(s["start"] == fmt(_mins(start_t)) for s in slots):
            raise SlotUnavailable("That time is not available.")
    end_t = _parse_time(fmt(_mins(start_t) + dur))
    try:
        with c.transaction():
            row = c.execute(
                "update appointments set appointment_date=%s, start_time=%s, end_time=%s, status='rescheduled' where id=%s returning *",
                (day, start_t, end_t, appt_id),
            ).fetchone()
    except psycopg.errors.ExclusionViolation:
        raise SlotUnavailable("That time overlaps another appointment.")
    p = fetch_one(c, "select full_name from patients where id=%s", (a["patient_id"],))
    create_notification(c, ntype="appointment_rescheduled", title="Appointment rescheduled",
                        message=f"{p['full_name']} moved to {day.isoformat()} {fmt(_mins(start_t))}.",
                        patient_id=a["patient_id"], appointment_id=appt_id,
                        dedupe_key=f"appt_resched:{appt_id}:{day.isoformat()}:{fmt(_mins(start_t))}")
    post_update(c, row, "rescheduled")        # tell the patient in their own chat
    return row


def set_status(c, appt_id, status: str, reason: str | None = None) -> dict:
    if status not in VALID_STATUSES:
        raise BookingError("Invalid status.")
    a = fetch_one(c, "select * from appointments where id=%s for update", (appt_id,))
    if not a:
        raise NotFound("Appointment not found.")
    if a["status"] in ("cancelled", "completed", "no_show") and status in LIVE_STATUSES:
        # re-opening could clash with a slot someone else now holds; the constraint will decide
        pass
    try:
        with c.transaction():
            row = c.execute(
                "update appointments set status=%s, cancel_reason=coalesce(%s, cancel_reason) where id=%s returning *",
                (status, reason, appt_id),
            ).fetchone()
    except psycopg.errors.ExclusionViolation:
        raise SlotUnavailable("That slot is now held by another appointment.")
    p = fetch_one(c, "select full_name from patients where id=%s", (a["patient_id"],))
    when = f"{a['appointment_date'].isoformat()} {fmt(_mins(a['start_time']))}"
    if status == "confirmed" and a["status"] != "confirmed":
        create_notification(c, ntype="appointment_confirmed", title="Appointment confirmed",
                            message=f"{p['full_name']} is confirmed for {when}.", patient_id=a["patient_id"],
                            appointment_id=appt_id, dedupe_key=f"appt_confirmed:{appt_id}")
    if status == "cancelled" and a["status"] != "cancelled":
        create_notification(c, ntype="appointment_cancelled", title="Appointment cancelled",
                            message=f"{p['full_name']} cancelled {when}." + (f" Reason: {reason}" if reason else ""),
                            patient_id=a["patient_id"], appointment_id=appt_id, dedupe_key=f"appt_cancelled:{appt_id}")
    if status == "completed":
        c.execute("update patients set patient_type='existing' where id=%s", (a["patient_id"],))
    if status != a["status"] and status in ("confirmed", "cancelled", "no_show"):
        post_update(c, row, status, reason)    # tell the patient in their own chat
    return row
