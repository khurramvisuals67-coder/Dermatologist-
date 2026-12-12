"""Doctor/admin API, part 1: summary, appointments, patients, treatment plans, notifications.
Every route requires a valid staff token."""
import uuid
from datetime import date as Date, datetime, timedelta

import psycopg.errors
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import conn, fetch_all, fetch_one, today_local
from ..security import require_staff
from ..services import booking as bk
from ..services.clinic import LIVE_STATUSES, normalize_phone, setting
from ..services.notifications import create_notification

router = APIRouter(prefix="/api", tags=["staff"], dependencies=[Depends(require_staff)])


def _booking_errors(fn):
    try:
        return fn()
    except bk.NotFound as e:
        raise HTTPException(404, str(e))
    except bk.SlotUnavailable as e:
        raise HTTPException(409, str(e))
    except bk.BookingError as e:
        raise HTTPException(422, str(e))


# --------------------------------------------------------------------------- summary
@router.get("/dashboard/summary")
def summary(date_from: Date | None = None, date_to: Date | None = None):
    today = today_local()
    date_to = date_to or today
    date_from = date_from or (date_to - timedelta(days=29))
    with conn() as c:
        lead = int(setting(c, "followup_lead_days", 3) or 0)
        live = list(LIVE_STATUSES)
        one = lambda sql, *p: fetch_one(c, sql, p)["n"]
        data = {
            "period": {"from": date_from, "to": date_to},
            "total_patients": one("select count(*) n from patients"),
            "new_patients_period": one("select count(*) n from patients where (created_at at time zone 'Asia/Karachi')::date between %s and %s", date_from, date_to),
            "today_appointments": one("select count(*) n from appointments where appointment_date=%s and status <> 'cancelled'", today),
            "upcoming_appointments": one("select count(*) n from appointments where appointment_date > %s and status = any(%s)", today, live),
            "pending_requests": one("select count(*) n from appointments where status in ('requested','pending_approval')"),
            "completed_period": one("select count(*) n from appointments where status='completed' and appointment_date between %s and %s", date_from, date_to),
            "cancelled_period": one("select count(*) n from appointments where status='cancelled' and appointment_date between %s and %s", date_from, date_to),
            "no_show_period": one("select count(*) n from appointments where status='no_show' and appointment_date between %s and %s", date_from, date_to),
            "active_treatment_plans": one("select count(*) n from treatment_plans where status='active'"),
            "followups_due": one("select count(*) n from treatment_plans where status='active' and next_followup_date <= %s", today + timedelta(days=lead)),
            "followups_overdue": one("select count(*) n from treatment_plans where status='active' and next_followup_date < %s", today),
            "patients_in_multi_session_plans": one(
                """select count(distinct patient_id) n from treatment_plans
                   where status='active' and (coalesce(planned_sessions,0) > 1 or (end_date is not null and end_date - start_date >= 60))"""),
            "unread_notifications": one("select count(*) n from notifications where not is_read"),
        }
        data["today_list"] = fetch_all(
            c, """select a.id, a.start_time, a.status, pt.full_name, pt.phone, a.patient_concern
                  from appointments a join patients pt on pt.id=a.patient_id
                  where a.appointment_date=%s and a.status <> 'cancelled' order by a.start_time""", (today,))
    return data


# --------------------------------------------------------------------------- appointments
APPT_SELECT = """select a.id, a.appointment_date, a.start_time, a.end_time, a.status, a.patient_concern, a.patient_note,
                        a.booking_source, a.cancel_reason, a.appointment_fee_pkr, a.created_at,
                        a.patient_id, pt.full_name as patient_name, pt.phone as patient_phone,
                        a.doctor_id, d.name as doctor_name, a.treatment_id, t.name as treatment_name
                 from appointments a
                 join patients pt on pt.id = a.patient_id
                 join doctors d on d.id = a.doctor_id
                 left join treatments t on t.id = a.treatment_id"""


@router.get("/appointments")
def list_appointments(date_from: Date | None = None, date_to: Date | None = None, status: str | None = None,
                      doctor_id: uuid.UUID | None = None, treatment_id: uuid.UUID | None = None,
                      q: str | None = Query(default=None, max_length=80), limit: int = Query(default=300, le=1000)):
    where, p = ["true"], []
    if date_from:
        where.append("a.appointment_date >= %s"); p.append(date_from)
    if date_to:
        where.append("a.appointment_date <= %s"); p.append(date_to)
    if status:
        where.append("a.status = any(%s)"); p.append(status.split(","))
    if doctor_id:
        where.append("a.doctor_id = %s"); p.append(doctor_id)
    if treatment_id:
        where.append("a.treatment_id = %s"); p.append(treatment_id)
    if q:
        where.append("(pt.full_name ilike %s or pt.phone_normalized like %s)"); p += [f"%{q}%", f"%{''.join(ch for ch in q if ch.isdigit())}%" if any(ch.isdigit() for ch in q) else "%\x00%"]
    with conn() as c:
        return fetch_all(c, f"{APPT_SELECT} where {' and '.join(where)} order by a.appointment_date, a.start_time limit %s", p + [limit])


class AppointmentCreate(BaseModel):
    patient_id: uuid.UUID | None = None
    full_name: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    doctor_id: uuid.UUID
    treatment_id: uuid.UUID | None = None
    date: Date
    start: str = Field(pattern=r"^\d{2}:\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    concern: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=500)
    status: str = "confirmed"
    enforce_schedule: bool = False


@router.post("/appointments", status_code=201)
def create_appointment(body: AppointmentCreate):
    with conn() as c:
        pid = body.patient_id
        if not pid:
            ph = normalize_phone(body.phone)
            if not ph or not body.full_name:
                raise HTTPException(422, "Provide an existing patient, or a full name and a valid Pakistani mobile number.")
            ex = fetch_one(c, "select id from patients where phone_normalized=%s", (ph,))
            pid = ex["id"] if ex else c.execute(
                "insert into patients (full_name, phone, phone_normalized, patient_type) values (%s,%s,%s,'new') returning id",
                (body.full_name.strip(), body.phone, ph)).fetchone()["id"]
        row = _booking_errors(lambda: bk.create_appointment(
            c, patient_id=pid, doctor_id=body.doctor_id, day=body.date, start=body.start, end=body.end,
            treatment_id=body.treatment_id, concern=body.concern, note=body.note, source="staff", status=body.status,
            enforce_schedule=body.enforce_schedule))
        return fetch_one(c, f"{APPT_SELECT} where a.id=%s", (row["id"],))


class AppointmentPatch(BaseModel):
    status: str | None = None
    reason: str | None = Field(default=None, max_length=300)
    date: Date | None = None
    start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    patient_note: str | None = Field(default=None, max_length=500)
    patient_concern: str | None = Field(default=None, max_length=300)
    treatment_id: uuid.UUID | None = None
    appointment_fee_pkr: int | None = Field(default=None, ge=0)


@router.patch("/appointments/{appt_id}")
def patch_appointment(appt_id: uuid.UUID, body: AppointmentPatch):
    with conn() as c:
        if not fetch_one(c, "select 1 from appointments where id=%s", (appt_id,)):
            raise HTTPException(404, "Appointment not found")
        if body.date and body.start:
            _booking_errors(lambda: bk.reschedule_appointment(c, appt_id, day=body.date, start=body.start))
        elif body.date or body.start:
            raise HTTPException(422, "To reschedule send both date and start.")
        if body.status:
            _booking_errors(lambda: bk.set_status(c, appt_id, body.status, body.reason))
        fields = {k: v for k, v in body.model_dump(exclude_unset=True).items()
                  if k in ("patient_note", "patient_concern", "treatment_id", "appointment_fee_pkr")}
        if fields:
            sets = ", ".join(f"{k}=%s" for k in fields)
            c.execute(f"update appointments set {sets} where id=%s", list(fields.values()) + [appt_id])
        return fetch_one(c, f"{APPT_SELECT} where a.id=%s", (appt_id,))


# --------------------------------------------------------------------------- patients
@router.get("/patients")
def list_patients(q: str | None = Query(default=None, max_length=80), limit: int = Query(default=100, le=500)):
    with conn() as c:
        where, p = "true", []
        if q:
            digits = "".join(ch for ch in q if ch.isdigit())
            where = "(full_name ilike %s" + (" or phone_normalized like %s)" if digits else ")")
            p = [f"%{q}%"] + ([f"%{digits}%"] if digits else [])
        return fetch_all(c, f"""select pt.id, pt.full_name, pt.phone, pt.patient_type, pt.created_at,
                    (select count(*) from appointments a where a.patient_id=pt.id) as appointment_count,
                    (select count(*) from treatment_plans tp where tp.patient_id=pt.id and tp.status='active') as active_plans
                    from patients pt where {where} order by pt.created_at desc limit %s""", p + [limit])


@router.get("/patients/{pid}")
def patient_detail(pid: uuid.UUID):
    with conn() as c:
        pt = fetch_one(c, "select * from patients where id=%s", (pid,))
        if not pt:
            raise HTTPException(404, "Patient not found")
        pt["appointments"] = fetch_all(c, f"{APPT_SELECT} where a.patient_id=%s order by a.appointment_date desc, a.start_time desc", (pid,))
        pt["main_concerns"] = [r["patient_concern"] for r in fetch_all(
            c, """select patient_concern from appointments where patient_id=%s and patient_concern is not null
                  group by patient_concern order by max(appointment_date) desc limit 5""", (pid,))]
        plans = fetch_all(c, PLAN_SELECT + " where p.patient_id=%s order by p.status, p.start_date desc", (pid,))
        pt["treatment_plans"] = plans
        return pt


class PatientIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(max_length=20)
    patient_type: str = "new"
    notes: str | None = Field(default=None, max_length=1000)


@router.post("/patients", status_code=201)
def create_patient(body: PatientIn):
    ph = normalize_phone(body.phone)
    if not ph:
        raise HTTPException(422, "Enter a valid Pakistani mobile number, e.g. 0300 1234567.")
    if body.patient_type not in ("new", "existing"):
        raise HTTPException(422, "patient_type must be new or existing")
    with conn() as c:
        ex = fetch_one(c, "select id from patients where phone_normalized=%s", (ph,))
        if ex:
            raise HTTPException(409, f"A patient with this phone number already exists ({ex['id']}).")
        return c.execute("insert into patients (full_name, phone, phone_normalized, patient_type, notes) values (%s,%s,%s,%s,%s) returning *",
                         (body.full_name.strip(), body.phone, ph, body.patient_type, body.notes)).fetchone()


class PatientPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    patient_type: str | None = None
    notes: str | None = Field(default=None, max_length=1000)


@router.patch("/patients/{pid}")
def patch_patient(pid: uuid.UUID, body: PatientPatch):
    data = body.model_dump(exclude_unset=True)
    if "phone" in data:
        ph = normalize_phone(data["phone"])
        if not ph:
            raise HTTPException(422, "Enter a valid Pakistani mobile number.")
        data["phone_normalized"] = ph
    if data.get("patient_type") not in (None, "new", "existing"):
        raise HTTPException(422, "patient_type must be new or existing")
    if not data:
        raise HTTPException(422, "Nothing to update")
    with conn() as c:
        try:
            with c.transaction():
                row = c.execute(f"update patients set {', '.join(f'{k}=%s' for k in data)} where id=%s returning *",
                                list(data.values()) + [pid]).fetchone()
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "Another patient already has this phone number.")
        if not row:
            raise HTTPException(404, "Patient not found")
        return row


# --------------------------------------------------------------------------- treatment plans
PLAN_SELECT = """select p.id, p.patient_id, pt.full_name as patient_name, pt.phone as patient_phone, p.doctor_id, d.name as doctor_name,
                        p.treatment_id, t.name as treatment_name, p.start_date, p.end_date, p.frequency_description,
                        p.planned_sessions, p.completed_sessions,
                        case when p.planned_sessions is null then null else greatest(p.planned_sessions - p.completed_sessions, 0) end as remaining_sessions,
                        p.next_followup_date, p.status, p.doctor_instructions,
                        case when p.status='active' and p.next_followup_date < current_date then 'overdue'
                             when p.status='active' and p.next_followup_date <= current_date + 3 then 'due_soon'
                             else null end as followup_state
                 from treatment_plans p join patients pt on pt.id=p.patient_id join treatments t on t.id=p.treatment_id
                 left join doctors d on d.id=p.doctor_id"""


@router.get("/treatment-plans")
def list_plans(status: str | None = None, patient_id: uuid.UUID | None = None, followup: str | None = None):
    where, p = ["true"], []
    if status:
        where.append("p.status = any(%s)"); p.append(status.split(","))
    if patient_id:
        where.append("p.patient_id=%s"); p.append(patient_id)
    if followup == "due":
        where.append("p.status='active' and p.next_followup_date <= current_date + 3")
    with conn() as c:
        return fetch_all(c, f"{PLAN_SELECT} where {' and '.join(where)} order by p.next_followup_date nulls last, p.start_date", p)


@router.get("/treatment-plans/{plan_id}")
def plan_detail(plan_id: uuid.UUID):
    with conn() as c:
        plan = fetch_one(c, PLAN_SELECT + " where p.id=%s", (plan_id,))
        if not plan:
            raise HTTPException(404, "Plan not found")
        plan["sessions"] = fetch_all(c, "select * from treatment_sessions where treatment_plan_id=%s order by session_number", (plan_id,))
        return plan


class PlanIn(BaseModel):
    patient_id: uuid.UUID
    treatment_id: uuid.UUID
    doctor_id: uuid.UUID | None = None
    start_date: Date
    end_date: Date | None = None
    frequency_description: str | None = Field(default=None, max_length=200)   # entered by the doctor, never guessed
    planned_sessions: int | None = Field(default=None, ge=1, le=100)
    next_followup_date: Date | None = None
    doctor_instructions: str | None = Field(default=None, max_length=1000)


def _check_plan_dates(start, end, nxt):
    if end and end < start:
        raise HTTPException(422, "End date cannot be before the start date.")
    if nxt and nxt < start:
        raise HTTPException(422, "Next follow-up cannot be before the start date.")


@router.post("/treatment-plans", status_code=201)
def create_plan(body: PlanIn):
    _check_plan_dates(body.start_date, body.end_date, body.next_followup_date)
    with conn() as c:
        row = c.execute(
            """insert into treatment_plans (patient_id, doctor_id, treatment_id, start_date, end_date, frequency_description,
                                            planned_sessions, next_followup_date, doctor_instructions)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (body.patient_id, body.doctor_id, body.treatment_id, body.start_date, body.end_date, body.frequency_description,
             body.planned_sessions, body.next_followup_date, body.doctor_instructions)).fetchone()
        if body.planned_sessions:
            for n in range(1, body.planned_sessions + 1):
                c.execute("insert into treatment_sessions (treatment_plan_id, session_number) values (%s,%s)", (row["id"], n))
        return fetch_one(c, PLAN_SELECT + " where p.id=%s", (row["id"],))


class PlanPatch(BaseModel):
    doctor_id: uuid.UUID | None = None
    end_date: Date | None = None
    frequency_description: str | None = Field(default=None, max_length=200)
    planned_sessions: int | None = Field(default=None, ge=1, le=100)
    next_followup_date: Date | None = None
    status: str | None = None
    doctor_instructions: str | None = Field(default=None, max_length=1000)


@router.patch("/treatment-plans/{plan_id}")
def patch_plan(plan_id: uuid.UUID, body: PlanPatch):
    data = body.model_dump(exclude_unset=True)
    if data.get("status") not in (None, "active", "paused", "completed", "cancelled"):
        raise HTTPException(422, "Invalid status")
    if not data:
        raise HTTPException(422, "Nothing to update")
    with conn() as c:
        cur = fetch_one(c, "select * from treatment_plans where id=%s", (plan_id,))
        if not cur:
            raise HTTPException(404, "Plan not found")
        _check_plan_dates(cur["start_date"], data.get("end_date", cur["end_date"]), data.get("next_followup_date", cur["next_followup_date"]))
        c.execute(f"update treatment_plans set {', '.join(f'{k}=%s' for k in data)} where id=%s", list(data.values()) + [plan_id])
        if data.get("planned_sessions"):  # add missing planned session rows (never delete history)
            have = {r["session_number"] for r in fetch_all(c, "select session_number from treatment_sessions where treatment_plan_id=%s", (plan_id,))}
            for n in range(1, data["planned_sessions"] + 1):
                if n not in have:
                    c.execute("insert into treatment_sessions (treatment_plan_id, session_number) values (%s,%s)", (plan_id, n))
        return fetch_one(c, PLAN_SELECT + " where p.id=%s", (plan_id,))


class SessionIn(BaseModel):
    session_number: int = Field(ge=1, le=100)
    status: str
    scheduled_date: Date | None = None
    completed_date: Date | None = None
    staff_note: str | None = Field(default=None, max_length=500)
    next_followup_date: Date | None = None   # the DOCTOR sets the next date; it is never computed


@router.post("/treatment-plans/{plan_id}/sessions")
def upsert_session(plan_id: uuid.UUID, body: SessionIn):
    if body.status not in ("planned", "completed", "missed", "cancelled"):
        raise HTTPException(422, "Invalid session status")
    with conn() as c:
        if not fetch_one(c, "select 1 from treatment_plans where id=%s", (plan_id,)):
            raise HTTPException(404, "Plan not found")
        done_date = body.completed_date or (today_local() if body.status == "completed" else None)
        c.execute(
            """insert into treatment_sessions (treatment_plan_id, session_number, status, scheduled_date, completed_date, staff_note)
               values (%s,%s,%s,%s,%s,%s)
               on conflict (treatment_plan_id, session_number) do update
               set status=excluded.status, scheduled_date=coalesce(excluded.scheduled_date, treatment_sessions.scheduled_date),
                   completed_date=excluded.completed_date, staff_note=coalesce(excluded.staff_note, treatment_sessions.staff_note)""",
            (plan_id, body.session_number, body.status, body.scheduled_date, done_date, body.staff_note))
        n = fetch_one(c, "select count(*) n from treatment_sessions where treatment_plan_id=%s and status='completed'", (plan_id,))["n"]
        c.execute("update treatment_plans set completed_sessions=%s where id=%s", (n, plan_id))
        if body.next_followup_date is not None:
            c.execute("update treatment_plans set next_followup_date=%s where id=%s", (body.next_followup_date, plan_id))
        plan = fetch_one(c, PLAN_SELECT + " where p.id=%s", (plan_id,))
        plan["sessions"] = fetch_all(c, "select * from treatment_sessions where treatment_plan_id=%s order by session_number", (plan_id,))
        return plan


# --------------------------------------------------------------------------- notifications
@router.get("/notifications")
def list_notifications(unread: bool = False, limit: int = Query(default=100, le=500)):
    with conn() as c:
        return fetch_all(
            c, f"""select n.*, pt.full_name as patient_name from notifications n left join patients pt on pt.id=n.patient_id
                   {'where not n.is_read' if unread else ''} order by n.is_read, n.created_at desc limit %s""", (limit,))


@router.post("/notifications/read-all")
def read_all():
    with conn() as c:
        c.execute("update notifications set is_read=true, read_at=now() where not is_read")
    return {"ok": True}


@router.post("/notifications/{nid}/read")
def mark_read(nid: uuid.UUID):
    with conn() as c:
        r = c.execute("update notifications set is_read=true, read_at=coalesce(read_at, now()) where id=%s returning id", (nid,)).fetchone()
    if not r:
        raise HTTPException(404, "Notification not found")
    return {"ok": True}


@router.post("/notifications/{nid}/acknowledge")
def acknowledge(nid: uuid.UUID):
    with conn() as c:
        r = c.execute("""update notifications set is_read=true, read_at=coalesce(read_at, now()), acknowledged_at=now(),
                         delivery_status='acknowledged' where id=%s returning id""", (nid,)).fetchone()
    if not r:
        raise HTTPException(404, "Notification not found")
    return {"ok": True}


class NotificationIn(BaseModel):
    type: str = "staff_task"
    title: str = Field(min_length=2, max_length=120)
    message: str = Field(min_length=2, max_length=500)
    patient_id: uuid.UUID | None = None
    due_at: datetime | None = None


@router.post("/notifications", status_code=201)
def create_staff_notification(body: NotificationIn):
    if body.type not in ("staff_task", "patient_note"):
        raise HTTPException(422, "Staff can only create staff_task or patient_note notifications.")
    with conn() as c:
        nid = create_notification(c, ntype=body.type, title=body.title, message=body.message, patient_id=body.patient_id, due_at=body.due_at)
    return {"id": nid}
