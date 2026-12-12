"""Doctor/admin API, part 2: doctors & schedules, treatment content review, settings, analytics, scheduler."""
import json
import uuid
from datetime import date as Date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import conn, fetch_all, fetch_one, today_local
from ..scheduler import run_checks
from ..security import require_staff
from ..services.clinic import get_settings_map, setting
from ..services.slots import get_available_slots

router = APIRouter(prefix="/api", tags=["staff admin"], dependencies=[Depends(require_staff)])


# --------------------------------------------------------------------------- doctors & schedules
@router.get("/doctors")
def list_doctors():
    with conn() as c:
        docs = fetch_all(c, "select * from doctors order by created_at")
        for d in docs:
            d["schedules"] = fetch_all(c, "select * from doctor_schedules where doctor_id=%s order by weekday", (d["id"],))
            d["exceptions"] = fetch_all(c, "select * from schedule_exceptions where doctor_id=%s and exception_date >= current_date - 1 order by exception_date, start_time", (d["id"],))
        return docs


class DoctorIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    role: str | None = Field(default=None, max_length=60)
    is_name_confirmed: bool = False
    is_active: bool = True


@router.post("/doctors", status_code=201)
def create_doctor(body: DoctorIn):
    with conn() as c:
        return c.execute("insert into doctors (name, role, is_name_confirmed, is_active) values (%s,%s,%s,%s) returning *",
                         (body.name.strip(), body.role, body.is_name_confirmed, body.is_active)).fetchone()


@router.patch("/doctors/{did}")
def patch_doctor(did: uuid.UUID, body: DoctorIn):
    with conn() as c:
        r = c.execute("update doctors set name=%s, role=%s, is_name_confirmed=%s, is_active=%s where id=%s returning *",
                      (body.name.strip(), body.role, body.is_name_confirmed, body.is_active, did)).fetchone()
        if not r:
            raise HTTPException(404, "Doctor not found")
        return r


class ScheduleIn(BaseModel):
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    slot_duration_minutes: int = Field(ge=5, le=240)
    break_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    break_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    is_active: bool = True
    note: str | None = Field(default=None, max_length=200)


@router.put("/doctors/{did}/schedules/{weekday}")
def upsert_schedule(did: uuid.UUID, weekday: int, body: ScheduleIn):
    if not 0 <= weekday <= 6:
        raise HTTPException(422, "weekday must be 0 (Monday) to 6 (Sunday)")
    if body.end_time <= body.start_time:
        raise HTTPException(422, "Closing time must be after opening time.")
    if (body.break_start is None) != (body.break_end is None) or (body.break_start and body.break_end <= body.break_start):
        raise HTTPException(422, "Give both break start and break end (end after start), or neither.")
    with conn() as c:
        if not fetch_one(c, "select 1 from doctors where id=%s", (did,)):
            raise HTTPException(404, "Doctor not found")
        return c.execute(
            """insert into doctor_schedules (doctor_id, weekday, start_time, end_time, slot_duration_minutes, break_start, break_end, is_active, note)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s)
               on conflict (doctor_id, weekday) do update set start_time=excluded.start_time, end_time=excluded.end_time,
                 slot_duration_minutes=excluded.slot_duration_minutes, break_start=excluded.break_start, break_end=excluded.break_end,
                 is_active=excluded.is_active, note=excluded.note returning *""",
            (did, weekday, body.start_time, body.end_time, body.slot_duration_minutes, body.break_start, body.break_end, body.is_active, body.note)).fetchone()


@router.delete("/doctors/{did}/schedules/{weekday}")
def delete_schedule(did: uuid.UUID, weekday: int):
    with conn() as c:
        c.execute("delete from doctor_schedules where doctor_id=%s and weekday=%s", (did, weekday))
    return {"ok": True}


class ExceptionIn(BaseModel):
    exception_date: Date
    exception_type: str
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    note: str | None = Field(default=None, max_length=200)


@router.post("/doctors/{did}/exceptions", status_code=201)
def add_exception(did: uuid.UUID, body: ExceptionIn):
    if body.exception_type not in ("leave", "holiday", "blocked", "extra_hours"):
        raise HTTPException(422, "Invalid exception type")
    if (body.start_time is None) != (body.end_time is None) or (body.start_time and body.end_time <= body.start_time):
        raise HTTPException(422, "Give both start and end time (end after start), or neither for the whole day.")
    if body.exception_type == "extra_hours" and not body.start_time:
        raise HTTPException(422, "Extra hours need a start and end time.")
    with conn() as c:
        if not fetch_one(c, "select 1 from doctors where id=%s", (did,)):
            raise HTTPException(404, "Doctor not found")
        return c.execute("insert into schedule_exceptions (doctor_id, exception_date, start_time, end_time, exception_type, note) values (%s,%s,%s,%s,%s,%s) returning *",
                         (did, body.exception_date, body.start_time, body.end_time, body.exception_type, body.note)).fetchone()


@router.delete("/exceptions/{eid}")
def delete_exception(eid: uuid.UUID):
    with conn() as c:
        c.execute("delete from schedule_exceptions where id=%s", (eid,))
    return {"ok": True}


@router.get("/slots")
def slots(doctor_id: uuid.UUID, date: Date, treatment_id: uuid.UUID | None = None):
    with conn() as c:
        dur = None
        if treatment_id:
            r = fetch_one(c, "select default_duration_minutes d from treatments where id=%s", (treatment_id,))
            dur = r["d"] if r else None
        return get_available_slots(c, doctor_id, date, dur)


# --------------------------------------------------------------------------- treatments & content review
@router.get("/treatments")
def list_treatments():
    with conn() as c:
        ts = fetch_all(c, """select t.id, t.name, cat.name as category, t.is_active from treatments t
                             left join treatment_categories cat on cat.id=t.category_id order by cat.display_order, t.display_order""")
        prices = fetch_all(c, "select * from treatment_prices order by treatment_id, display_order, variant_name")
        for t in ts:
            t["prices"] = [p for p in prices if p["treatment_id"] == t["id"]]
        return ts


@router.get("/content-review")
def content_review():
    """Everything the clinic still has to confirm before it can be shown to patients."""
    with conn() as c:
        return {
            "flags": fetch_all(c, "select * from data_review_flags order by status, case severity when 'high' then 0 when 'medium' then 1 else 2 end, topic"),
            "information": fetch_all(c, """select i.*, t.name as treatment_name from treatment_information i join treatments t on t.id=i.treatment_id
                                           order by i.review_status, t.name"""),
            "prices": fetch_all(c, """select p.*, t.name as treatment_name from treatment_prices p join treatments t on t.id=p.treatment_id
                                      where p.review_status <> 'approved' order by t.name"""),
            "mappings": fetch_all(c, """select tc.id, tc.review_status, tc.source_reference, tc.variant_names, t.name as treatment_name, cn.name as concern_name
                                        from treatment_concerns tc join treatments t on t.id=tc.treatment_id join concerns cn on cn.id=tc.concern_id
                                        where tc.review_status <> 'approved' order by cn.name, t.name"""),
        }


class ReviewIn(BaseModel):
    review_status: str
    approved_by: str | None = Field(default=None, max_length=80)
    answer: str | None = Field(default=None, max_length=2000)


def _check_review(v: str):
    if v not in ("needs_review", "approved", "rejected"):
        raise HTTPException(422, "review_status must be needs_review, approved or rejected")


@router.patch("/treatment-information/{iid}")
def review_information(iid: uuid.UUID, body: ReviewIn):
    _check_review(body.review_status)
    with conn() as c:
        r = c.execute("""update treatment_information set review_status=%s, approved_by=%s, answer=coalesce(%s, answer)
                         where id=%s returning *""", (body.review_status, body.approved_by if body.review_status == "approved" else None, body.answer, iid)).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        return r


class PriceReviewIn(BaseModel):
    review_status: str | None = None
    price_pkr: int | None = Field(default=None, ge=0)
    price_note: str | None = Field(default=None, max_length=300)


@router.patch("/treatment-prices/{pid}")
def review_price(pid: uuid.UUID, body: PriceReviewIn):
    data = body.model_dump(exclude_unset=True)
    if "review_status" in data:
        _check_review(data["review_status"])
    if not data:
        raise HTTPException(422, "Nothing to update")
    with conn() as c:
        r = c.execute(f"update treatment_prices set {', '.join(f'{k}=%s' for k in data)} where id=%s returning *", list(data.values()) + [pid]).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        return r


@router.patch("/treatment-concerns/{mid}")
def review_mapping(mid: uuid.UUID, body: ReviewIn):
    _check_review(body.review_status)
    with conn() as c:
        r = c.execute("update treatment_concerns set review_status=%s where id=%s returning *", (body.review_status, mid)).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        return r


@router.patch("/review-flags/{fid}")
def resolve_flag(fid: uuid.UUID, resolved: bool = True):
    with conn() as c:
        r = c.execute("update data_review_flags set status=%s, resolved_at=case when %s then now() else null end where id=%s returning *",
                      ("resolved" if resolved else "open", resolved, fid)).fetchone()
        if not r:
            raise HTTPException(404, "Not found")
        return r


# --------------------------------------------------------------------------- settings
@router.get("/settings")
def get_settings_api():
    with conn() as c:
        return get_settings_map(c)


class SettingIn(BaseModel):
    value: object | None = None
    is_confirmed: bool = True


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn):
    if key == "confirmation_mode" and body.value not in ("auto_confirm", "staff_approval"):
        raise HTTPException(422, "confirmation_mode must be auto_confirm or staff_approval")
    with conn() as c:
        if not fetch_one(c, "select 1 from clinic_settings where key=%s", (key,)):
            raise HTTPException(404, "Unknown setting")
        c.execute("update clinic_settings set value=%s::jsonb, is_confirmed=%s where key=%s", (json.dumps(body.value), body.is_confirmed, key))
        return get_settings_map(c)[key]


# --------------------------------------------------------------------------- analytics
@router.get("/analytics")
def analytics(granularity: str = Query(default="day", pattern="^(day|week|month)$"),
              date_from: Date | None = None, date_to: Date | None = None):
    today = today_local()
    date_to = date_to or today
    date_from = date_from or (date_to - timedelta(days=89 if granularity == "day" else 364))
    with conn() as c:
        lead = int(setting(c, "followup_lead_days", 3) or 0)
        appts = fetch_all(c, f"""select date_trunc(%s, appointment_date::timestamp)::date as bucket, count(*) as total,
                                   count(*) filter (where status='completed') completed, count(*) filter (where status='cancelled') cancelled,
                                   count(*) filter (where status='no_show') no_show
                                 from appointments where appointment_date between %s and %s group by 1 order by 1""", (granularity, date_from, date_to))
        pats = fetch_all(c, """select date_trunc(%s, created_at at time zone 'Asia/Karachi')::date as bucket, count(*) as total
                               from patients where (created_at at time zone 'Asia/Karachi')::date between %s and %s group by 1 order by 1""",
                         (granularity, date_from, date_to))
        top = fetch_all(c, """select coalesce(t.name, 'Consultation / not specified') as name, count(*) as count
                              from appointments a left join treatments t on t.id=a.treatment_id
                              where a.appointment_date between %s and %s and a.status <> 'cancelled' group by 1 order by 2 desc, 1 limit 10""", (date_from, date_to))
        status = fetch_all(c, "select status, count(*) as count from appointments where appointment_date between %s and %s group by 1 order by 2 desc", (date_from, date_to))
        new_n = fetch_one(c, "select count(*) n from patients where (created_at at time zone 'Asia/Karachi')::date between %s and %s", (date_from, date_to))["n"]
        ret_n = fetch_one(c, """select count(distinct a.patient_id) n from appointments a join patients p on p.id=a.patient_id
                                where a.appointment_date between %s and %s and (p.created_at at time zone 'Asia/Karachi')::date < %s""", (date_from, date_to, date_from))["n"]
        fu = {
            "due_soon": fetch_one(c, "select count(*) n from treatment_plans where status='active' and next_followup_date between %s and %s", (today, today + timedelta(days=lead)))["n"],
            "overdue": fetch_one(c, "select count(*) n from treatment_plans where status='active' and next_followup_date < %s", (today,))["n"],
            "completed_sessions_in_period": fetch_one(c, "select count(*) n from treatment_sessions where status='completed' and completed_date between %s and %s", (date_from, date_to))["n"],
            "missed_sessions_in_period": fetch_one(c, "select count(*) n from treatment_sessions where status='missed' and scheduled_date between %s and %s", (date_from, date_to))["n"],
        }
    return {"granularity": granularity, "period": {"from": date_from, "to": date_to}, "appointments_over_time": appts, "patients_over_time": pats,
            "top_treatments": top, "status_breakdown": status, "new_vs_returning": {"new": new_n, "returning": ret_n}, "followups": fu}


# --------------------------------------------------------------------------- scheduler (manual trigger for testing)
@router.post("/admin/run-scheduler")
def run_scheduler_now():
    with conn() as c:
        return run_checks(c)
